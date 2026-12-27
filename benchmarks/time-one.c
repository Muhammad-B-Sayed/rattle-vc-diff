// Measure a fresh decoder process without the Python runner's memory footprint.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static double ms(struct timeval t) {
    return 1000.0 * t.tv_sec + 0.001 * t.tv_usec;
}

static double elapsed(struct timespec start, struct timespec end) {
    return 1000.0 * (end.tv_sec - start.tv_sec) + 1e-6 * (end.tv_nsec - start.tv_nsec);
}

// Read rollups only on a separate, untimed memory pass. Some short-lived
// processes exit before the first complete sample. Keep the count explicit.
static long samples, anon_peak, private_peak;

static void sample_memory(pid_t child) {
    char path[64], line[192];
    snprintf(path, sizeof path, "/proc/%d/smaps_rollup", child);
    struct pollfd fd = {.fd = syscall(SYS_pidfd_open, child, 0), .events = POLLIN};
    if (fd.fd < 0) return;
    do {
        FILE *file = fopen(path, "r");
        if (!file) break;
        long anon = -1, clean = -1, dirty = -1;
        while (fgets(line, sizeof line, file)) {
            if (sscanf(line, "Anonymous: %ld", &anon) == 1) continue;
            if (sscanf(line, "Private_Clean: %ld", &clean) == 1) continue;
            sscanf(line, "Private_Dirty: %ld", &dirty);
        }
        fclose(file);
        if (anon >= 0 && clean >= 0 && dirty >= 0) {
            samples++;
            if (anon > anon_peak) anon_peak = anon;
            if (clean + dirty > private_peak) private_peak = clean + dirty;
        }
    } while (poll(&fd, 1, 2) == 0);
    close(fd.fd);
}

static volatile sig_atomic_t decoder;
static void timeout(int sig) {
    (void)sig;
    if (decoder > 0) kill(decoder, SIGKILL);
}

int main(int argc, char **argv) {
    if (argc < 2) return 2;
    int matrix = !strcmp(argv[1], "--matrix");
    int disable = 0, sample = 0;
    const char *sync_path = NULL;
    if (matrix) {
        if (argc < 6) return 2;
        disable = !strcmp(argv[2], "off");
        sample = !strcmp(argv[3], "sample");
        if ((!disable && strcmp(argv[2], "allowed")) ||
            (!sample && strcmp(argv[3], "time"))) return 2;
        if (strcmp(argv[4], "-")) sync_path = argv[4];
        argv += 4;
        if (prctl(PR_SET_THP_DISABLE, disable, 0, 0, 0) ||
            prctl(PR_GET_THP_DISABLE, 0, 0, 0, 0) != disable) {
            perror("per-process THP policy");
            return 3;
        }
        if (signal(SIGALRM, timeout) == SIG_ERR) return 3;
    }
    struct timespec start, finish;
    struct rusage usage;
    posix_spawn_file_actions_t actions;
    if (posix_spawn_file_actions_init(&actions) ||
        posix_spawn_file_actions_addopen(&actions, STDOUT_FILENO, "/dev/null", O_WRONLY, 0))
        return 3;
    pid_t child;
    if (clock_gettime(CLOCK_MONOTONIC, &start)) return 3;
    int err = posix_spawnp(&child, argv[1], &actions, NULL, argv + 1, environ);
    if (err) {
        errno = err;
        perror("posix_spawnp");
        return 3;
    }
    if (matrix) {
        decoder = child;
        alarm(180);
        if (sample) sample_memory(child);
    }
    int status;
    pid_t got;
    do {
        got = wait4(child, &status, 0, &usage);
    } while (got == -1 && errno == EINTR);
    if (got != child || clock_gettime(CLOCK_MONOTONIC, &finish)) return 3;
    if (matrix) {
        decoder = 0;
        alarm(0);
    }
    posix_spawn_file_actions_destroy(&actions);
    if (!WIFEXITED(status) || WEXITSTATUS(status)) {
        fprintf(stderr, "Decoder wait status %d\n", status);
        return matrix ? 4 : 1;
    }
    double sync_ms = 0;
    if (sync_path) {
        int fd = open(sync_path, O_WRONLY | O_CLOEXEC);
        struct timespec synced;
        if (fd < 0 || fsync(fd) || close(fd) || clock_gettime(CLOCK_MONOTONIC, &synced)) {
            perror("sync output");
            return 3;
        }
        sync_ms = elapsed(finish, synced);
    }
    printf("%.6f %.3f %.3f %ld %ld %ld", elapsed(start, finish), ms(usage.ru_utime), ms(usage.ru_stime),
           usage.ru_maxrss, usage.ru_minflt, usage.ru_majflt);
    if (matrix) printf(" %d %.6f %ld %ld %ld", disable, sync_ms, samples, anon_peak, private_peak);
    putchar('\n');
    return 0;
}
