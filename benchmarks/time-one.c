// Measure a fresh decoder process without the Python runner's memory footprint.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static double ms(struct timeval t) {
    return 1000.0 * t.tv_sec + 0.001 * t.tv_usec;
}

int main(int argc, char **argv) {
    if (argc < 2) return 2;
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
    int status;
    pid_t got;
    do {
        got = wait4(child, &status, 0, &usage);
    } while (got == -1 && errno == EINTR);
    if (got != child || clock_gettime(CLOCK_MONOTONIC, &finish)) return 3;
    posix_spawn_file_actions_destroy(&actions);
    if (!WIFEXITED(status) || WEXITSTATUS(status)) {
        fprintf(stderr, "Decoder wait status %d\n", status);
        return 1;
    }
    double wall = 1000.0 * (finish.tv_sec - start.tv_sec) +
                  1e-6 * (finish.tv_nsec - start.tv_nsec);
    printf("%.6f %.3f %.3f %ld %ld %ld\n", wall, ms(usage.ru_utime), ms(usage.ru_stime),
           usage.ru_maxrss, usage.ru_minflt, usage.ru_majflt);
    return 0;
}
