#!/usr/bin/env python3
"""Check independent dense windows, worker writes and fallback error ordering."""

import argparse
import os
from pathlib import Path
import random
import resource
import select
import signal
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import build_window, encode_varint as var

MIB = 1 << 20
HEADER = b"\xd6\xc3\xc4\0\0"
KEEP = b"preserve existing output"
TIMEOUT = 30
SHORT = MIB + 23
NO_THP = [sys.executable, "-B", ROOT / "benchmarks/no-huge-pages.py"]


def fixture(src, in_place, expected):
    """Write each answer directly from dictionary slices, literal bytes and repetitions."""
    rng = random.Random(3284065)
    windows = []
    sizes = [7 * MIB + 9, 10 * MIB - 5, 4 * MIB + 1, 14 * MIB - 31,
             8 * MIB + 17, 16 * MIB, 9 * MIB + 113]
    with src.open("wb") as source, in_place.open("wb") as twin, expected.open("wb") as target:
        for i, size in enumerate(sizes):
            dictionary = rng.randbytes(512 * 1024 + 13 * i)
            offset = i * 10 * MIB + 137
            if i == len(sizes) - 1:
                offset = 65 * MIB + 73 - len(dictionary)
            # Keep a second sparse input for the destructive same-path case.
            for f in (source, twin):
                f.seek(offset)
                f.write(dictionary)

            literal = rng.randbytes(MIB if i == 0 else 37 + i)
            data = bytearray(literal)
            codes = bytearray(b"\x01" + var(len(literal)))
            addresses = bytearray()
            prefix = bytearray(literal)
            for _ in range(23000 if i == 0 else 53 * i):
                pos = rng.randrange(len(dictionary) - 12)
                seed = dictionary[pos:pos + 13]
                edit = rng.randbytes(9)
                # ADD 8, COPY 13 from source, COPY 31 from HERE - 13, RUN 3.
                codes += b"\x09\x13\x0d\x23\x1f\x00\x03"
                addresses += var(pos) + var(13)
                data += edit
                prefix += edit[:8] + seed + (seed * 3)[:31] + edit[8:] * 3

            # Read through the segment end, including source EOF in the last window.
            remaining = size - len(prefix) - len(dictionary)
            codes += b"\x13" + var(len(dictionary)) + b"\x00" + var(remaining)
            addresses += b"\0"
            data.append(i + 1)
            target.write(prefix)
            target.write(dictionary)
            block = bytes([i + 1]) * (64 * 1024)
            while remaining:
                n = min(remaining, len(block))
                target.write(block[:n])
                remaining -= n
            # Exceed the stream planner's 128 KiB budget in the first window
            # so this patch exercises the independent window checker.
            if i == 0:
                assert 140000 <= len(codes) <= 230000
            windows.append(build_window(win_ind=1, seg_len=len(dictionary), seg_pos=offset,
                                        target_len=size, data=bytes(data), inst=bytes(codes),
                                        addr=bytes(addresses)))
    assert 64 * MIB < sum(sizes) < 2 * src.stat().st_size
    assert sum(map(len, windows)) > src.stat().st_size // 64
    return windows


def heavy_fixture(src, patch, expected):
    # Eight equal costs split two windows per writer on eight CPUs. The
    # 16 MiB of literals also makes the fault-based reader choice eligible.
    rng = random.Random(8743)
    codes = b"\x09" * (2 * MIB // 8) + b"\x13" + var(7 * MIB)
    with src.open("rb") as source, patch.open("wb") as delta, expected.open("wb") as target:
        delta.write(HEADER)
        for i in range(8):
            literal = rng.randbytes(2 * MIB)
            offset = i * 8 * MIB + 71
            delta.write(build_window(win_ind=1, seg_len=7 * MIB, seg_pos=offset,
                                     target_len=9 * MIB, data=literal, inst=codes, addr=b"\0"))
            target.write(literal)
            source.seek(offset)
            target.write(source.read(7 * MIB))
    assert expected.stat().st_size == 72 * MIB
    assert patch.stat().st_size >= 16 * MIB and len(codes) > 2 * (9 * MIB // 128)


def worker_bytes(proc):
    # Wait for exit without reaping. Linux keeps aggregate and main-thread
    # counters until waitpid. Their difference counts writes by joined workers,
    # even if a worker ran too briefly to be sampled while decoding.
    fd = os.pidfd_open(proc.pid)
    try:
        if not select.select([fd], [], [], TIMEOUT)[0]:
            raise subprocess.TimeoutExpired(proc.args, TIMEOUT)
        root = Path(f"/proc/{proc.pid}")

        def written(path):
            return int(dict(line.split() for line in path.read_text().splitlines())["wchar:"])

        return written(root / "io") - written(root / "task" / str(proc.pid) / "io")
    finally:
        os.close(fd)


def exercise(candidate, directory, reference):
    src, patch, out, expected = (directory / name for name in ("src", "patch", "out", "expected"))
    in_place = directory / "in-place"
    windows = fixture(src, in_place, expected)
    body = HEADER + b"".join(windows)
    patch.write_bytes(body)
    size = expected.stat().st_size
    cpus = sorted(os.sched_getaffinity(0))
    width = min(4, len(cpus))
    checks = 0

    def compare(dest):
        subprocess.run(["cmp", "--", expected, dest], check=True, timeout=TIMEOUT)

    env = os.environ.copy()
    env.pop("XDELTA", None)
    subprocess.run([reference, "-d", "-q", "-D", "-R", "-s", src, patch, out],
                   check=True, timeout=TIMEOUT, env=env)
    compare(out)

    def check(name, limit=size, error=None, *, source=src, dest=out, workers=None,
              count=width, refuse=False, short=False, no_thp=False, worker_total=None):
        nonlocal checks
        if dest == out:
            out.write_bytes(KEEP)
            if not error:
                with out.open("ab") as f:
                    f.truncate(size + 23)
        args = [candidate, source, patch, dest]
        if no_thp:
            args = NO_THP + args
        if limit is not None:
            args.append(str(limit))

        def restrict():
            os.sched_setaffinity(0, cpus[:count])
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            if refuse:
                resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
            if short:
                signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
                resource.setrlimit(resource.RLIMIT_FSIZE, (SHORT, SHORT))

        with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              preexec_fn=restrict) as proc:
            try:
                written = None
                if workers is not None or worker_total is not None:
                    try:
                        written = worker_bytes(proc)
                    except (AttributeError, PermissionError, FileNotFoundError, NotImplementedError) as e:
                        print(f"{name}: skipping unavailable worker counters: {e}", file=sys.stderr)
                stdout, stderr = proc.communicate(timeout=TIMEOUT)
            except BaseException:
                proc.kill()
                raise
        status = (1, f"ERR:{error}\n".encode()) if error else (0, b"")
        if dest == Path("/dev/full") or short:
            status = (3, b"")
        if stdout or (proc.returncode, stderr) != status:
            sys.exit(f"{name}: expected {status}, got {proc.returncode}, {stdout[:100]!r}, {stderr[:100]!r}")
        if written is not None and worker_total is not None and written != worker_total:
            sys.exit(f"{name}: workers wrote {written} bytes, expected {worker_total}")
        if written is not None and workers is not None:
            valid = 0 < written < size if workers else written == 0
            if not valid:
                sys.exit(f"{name}: unexpected worker write count {written} of {size}")
        if short:
            if dest.stat().st_size != SHORT:
                sys.exit(f"{name}: expected a partial write of {SHORT} bytes")
            subprocess.run(["cmp", "-n", str(SHORT), expected, dest], check=True, timeout=TIMEOUT)
        elif error:
            if out.stat().st_size != len(KEEP) or out.read_bytes() != KEEP:
                sys.exit(f"{name}: decode failure changed the destination")
        elif dest.is_file():
            compare(dest)
        checks += 1

    for count in (1, 2, 4):
        if count <= width:
            check(f"{count} CPUs", count=count, workers=count > 1)
    if width >= 2 and os.getuid() != 0:
        check("refused thread creation", refuse=True, workers=False)
    check("larger ceiling", 2 ** 31)
    check("default ceiling", None, "OutputTooSmall")
    check("short by one", size - 1, "OutputTooSmall")

    # Both windows have valid framing. A failed parallel validation must
    # preserve the source before the ordinary decoder selects the first error.
    invalid = build_window(win_ind=0, seg_len=0, seg_pos=0, target_len=1,
                           data=b"", inst=b"\x13\x01", addr=b"\0")
    crossing = build_window(win_ind=1, seg_len=1, seg_pos=137, target_len=2,
                            data=b"", inst=b"\x13\x02", addr=b"\0")
    patch.write_bytes(body + invalid)
    check("late bad address", size + 1, "InvalidAddress")
    check("capacity before bad address", size, "OutputTooSmall")
    patch.write_bytes(HEADER + windows[0] + crossing + b"".join(windows[1:]) + invalid)
    check("first of two instruction errors", size + 3, "CrossSegmentCopy")
    check("bad instruction before later capacity", size, "CrossSegmentCopy")

    patch.write_bytes(body)
    if Path("/dev/full").exists():
        check("full device", dest=Path("/dev/full"))
    fifo = directory / "fifo"
    os.mkfifo(fifo)
    with subprocess.Popen(["cmp", "--", expected, fifo]) as reader:
        try:
            check("ordered FIFO", dest=fifo)
            if reader.wait(timeout=TIMEOUT):
                sys.exit("FIFO output differed")
        finally:
            if reader.poll() is None:
                reader.kill()

    check("patch as output", dest=patch)
    patch.write_bytes(body)
    check("source as output", source=in_place, dest=in_place)
    in_place.unlink()
    alias = directory / "alias"
    alias.hardlink_to(src)
    check("linked source as output", dest=alias)
    compare(src)
    if len(cpus) >= 8:
        # Reuse the verified in-place result as the new source.
        heavy_fixture(src, patch, expected)
        size = expected.stat().st_size
        width = 8
        check("four writers", size, count=8, worker_total=54 * MIB)
        probe = subprocess.run(NO_THP + ["/bin/true"], capture_output=True, timeout=TIMEOUT)
        if not probe.returncode:
            check("four writers without THP", size, count=8, worker_total=54 * MIB, no_thp=True)
        elif b"failed to disable huge pages" in probe.stderr:
            print("Skipping unsupported per-process THP disable", file=sys.stderr)
        else:
            sys.exit(f"THP probe failed: {probe.stderr!r}")
        check("partial worker write", size, count=8, short=True, worker_total=SHORT)
    else:
        print("Skipping heavy windows: fewer than eight CPUs available", file=sys.stderr)
    print(f"Passed {checks} dense window checks and xdelta3, up to {width} CPUs, {size} bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--xdelta3", type=Path, default=ROOT / "build/references/xdelta3")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        exercise(args.candidate.resolve(), Path(tmp), args.xdelta3)
