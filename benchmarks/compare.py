"""Compare file-to-file VCDIFF decoders on Linux. See benchmarks/README.md."""

import argparse
import math
import os
from pathlib import Path
import random
import signal
import statistics
import subprocess
import tempfile
import time

REFS = Path(__file__).resolve().parents[1] / "build" / "references"
XDELTA = REFS / "xdelta3"
VCDIFF = REFS / "vcdiff"
TIMEOUT = 60


def varint(n):
    groups = bytearray([n & 127])
    while n >= 128:
        n >>= 7
        groups.append(128 | (n & 127))
    return groups[::-1]


def overlap(size, source, patch):
    source.write_bytes(b"")
    seed = b"patch-7"
    # ADD 7, then variable-size COPY in SELF mode from target address zero.
    inst = bytes([1 + len(seed), 19]) + varint(size - len(seed))
    body = varint(size) + bytes([0, len(seed), len(inst), 1]) + seed + inst + b"\0"
    patch.write_bytes(b"\xd6\xc3\xc4\0\0\0" + varint(len(body)) + body)
    return (seed * math.ceil(size / len(seed)))[:size]


def edits(size, source, patch):
    # Change one region per page of a binary image. Vary edit lengths to shift matches.
    rng = random.Random(3284)
    original = rng.randbytes(size)
    source.write_bytes(original)
    target = bytearray()
    for start in range(0, size, 4096):
        page = original[start:start + 4096]
        pos = rng.randrange(64, 3968)
        target += page[:pos] + rng.randbytes(rng.randrange(97)) + page[pos + 48:]
    edited = source.with_name("edited")
    edited.write_bytes(target)
    subprocess.run([XDELTA, "-e", "-D", "-S", "none", "-A", "-n", "-s",
                    source, edited, patch], check=True, timeout=TIMEOUT)
    return target


def timeout(signum, frame):
    raise TimeoutError(f"decode exceeded {TIMEOUT}s")


def measure(command, output, expected):
    output.unlink(missing_ok=True)
    start = time.perf_counter_ns()
    pid = os.posix_spawn(command[0], command, os.environ)
    signal.alarm(TIMEOUT)
    try:
        _, status, usage = os.wait4(pid, 0)
    except TimeoutError:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        raise
    finally:
        signal.alarm(0)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    code = os.waitstatus_to_exitcode(status)
    if code:
        raise RuntimeError(f"exit {code}")
    if not output.is_file() or output.stat().st_size != len(expected):
        raise RuntimeError("missing or wrong-sized target")
    if output.read_bytes() != expected:
        raise RuntimeError("incorrect target bytes")
    return elapsed, usage.ru_maxrss


def compare(case, size, candidates, warm, sized):
    with tempfile.TemporaryDirectory() as directory:
        src, patch, out = [Path(directory) / name for name in ("source", "patch", "output")]
        expected = case(size, src, patch)
        commands = {
            "xdelta3": [XDELTA, "-d", "-q", "-D", "-R", "-s", src, patch, out],
            "vcdiff": [VCDIFF, "decode", f"--dictionary={src}", f"--delta={patch}", f"--target={out}"],
        }
        for name, path in candidates.items():
            commands[name] = [path, src, patch, out]
            if sized:
                commands[name].append(str(len(expected)))

        print(f"# {case.__name__} source={src.stat().st_size} "
              f"patch={patch.stat().st_size} target={len(expected)} bytes")
        print("program\tfirst_ms\twarm_median_ms\twarm_p95_ms\tpeak_rss_upper_KiB")
        for name, args in commands.items():
            command = list(map(str, args))
            samples = []
            peak = 0
            for run in range(warm + 1):
                try:
                    ms, rss = measure(command, out, expected)
                except (OSError, RuntimeError) as exc:
                    raise SystemExit(f"{case.__name__} {name} run {run + 1}: {exc}") from exc
                samples.append(ms)
                peak = max(peak, rss)
            first, *rest = samples
            p95 = sorted(rest)[math.ceil(0.95 * warm) - 1]
            print(f"{name}\t{first:.3f}\t{statistics.median(rest):.3f}\t{p95:.3f}\t{peak}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", action="append", required=True, metavar="NAME=PATH")
    parser.add_argument("--kib", type=int, default=1024, help="base size in KiB (4..8192)")
    parser.add_argument("--warm", type=int, default=20, help="runs after the first (1..1000)")
    parser.add_argument("--sized", action="store_true",
                        help="give candidates the known output size to avoid retries")
    args = parser.parse_args()
    if not 4 <= args.kib <= 8192 or not 1 <= args.warm <= 1000:
        parser.error("expected --kib 4..8192 and --warm 1..1000")
    candidates = {}
    for value in args.candidate:
        name, _, path = value.partition("=")
        if not name or not path or any(c.isspace() for c in name):
            parser.error("expected NAME=PATH with a nonempty name without spaces")
        if name in candidates or name in ("xdelta3", "vcdiff"):
            parser.error(f"duplicate or reserved name: {name}")
        candidates[name] = Path(path).absolute()
    for path in (XDELTA, VCDIFF, *candidates.values()):
        if not path.is_file() or not os.access(path, os.X_OK):
            parser.error(f"missing or non-executable: {path}")

    os.environ.pop("XDELTA", None)
    os.environ["LC_ALL"] = "C"
    signal.signal(signal.SIGALRM, timeout)
    print(f"# first=1 warm={args.warm} sized={args.sized} driver_fallbacks=0")
    for case in (overlap, edits):
        try:
            compare(case, args.kib * 1024, candidates, args.warm, args.sized)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SystemExit(f"{case.__name__}: {exc}") from exc


if __name__ == "__main__":
    main()
