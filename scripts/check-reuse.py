#!/usr/bin/env python3
"""Check dense single-CPU decoding with overlapping input and output storage."""

import argparse
import os
from pathlib import Path
import random
import resource
import signal
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import build_window, encode_varint as var

MIB = 1 << 20
BLOCK = 64 * 1024
HISTORY = 80 * MIB
STEP = BLOCK // 2 + 1
# Leave a block after the last dictionary. An off-by-one read must yield
# wrong bytes rather than hit EOF and silently retry via the fallback.
SOURCE_SIZE = 4 * HISTORY + 3 * STEP + BLOCK
KEEP = b"preserve existing destination"
NO_THP = [sys.executable, "-B", ROOT / "benchmarks/no-huge-pages.py"]


def layout():
    """Yield dictionary offset, length and relative COPY address per window."""
    for _ in range(8):
        yield 0, 0, 0
    # The joined decoder needs padding here. Its output ends at the dictionary.
    yield 37, BLOCK, 0
    edge = 2 * HISTORY
    for i in range(3):
        # Fill the cache exactly. The next COPY spans retained and new bytes.
        yield edge - 2 * MIB, 2 * MIB, 19
        yield edge - MIB, MIB + STEP, MIB + STEP - BLOCK
        if i == 0:
            # A zero-length VCD_SOURCE behind the cache must need no reads.
            yield 3, 0, 0
        # Go back to the first retained byte after compaction.
        yield edge + STEP - HISTORY, BLOCK, 0
        edge += HISTORY + STEP


def windows():
    for i, (offset, length, address) in enumerate(layout()):
        seed = random.Random(328400 + i).randbytes(BLOCK)
        size = 5 * MIB + 17 * i if length else 2 * MIB
        yield offset, length, address, seed, size


def fixture(src, patch):
    size = 0
    with src.open("wb") as source, patch.open("wb") as delta:
        source.truncate(SOURCE_SIZE)
        delta.write(b"\xd6\xc3\xc4\0\0")
        for offset, length, address, seed, n in windows():
            if length:
                source.seek(offset + address)
                source.write(seed)
                # SELF from the dictionary, then overlapping SELF from target byte 0.
                codes = b"\x13" + var(BLOCK) + b"\x13" + var(n - BLOCK)
                addr = var(address) + var(length)
                data = b""
            else:
                data = seed * (n // BLOCK)
                if size == 0:
                    # Fixed ADD 8 exceeds the file planner's instruction budget.
                    codes = b"\x09" * (n // 8)
                    assert len(codes) > 131072
                else:
                    codes = b"\x01" + var(n)
                addr = b""
            delta.write(build_window(win_ind=int(offset != 0), seg_pos=offset, seg_len=length,
                                     target_len=n, data=data, inst=codes, addr=addr))
            size += n
    assert patch.stat().st_size > max(16 * MIB, SOURCE_SIZE // 64)
    assert 64 * MIB < size < SOURCE_SIZE
    return size


def compare(name, path):
    # Regenerate the intended bytes even when the decoder replaced either input.
    with path.open("rb") as output:
        for i, (_, _, _, seed, size) in enumerate(windows()):
            for pos in range(0, size, BLOCK):
                expected = seed[:size - pos]
                if output.read(len(expected)) != expected:
                    sys.exit(f"{name}: mismatch in window {i} at block offset {pos}")
        if output.read(1):
            sys.exit(f"{name}: extra output")


def exercise(candidate, directory):
    src, patch, out, link = (directory / p for p in ("source", "patch", "out", "link"))
    cpu = min(os.sched_getaffinity(0))
    pinned = ["taskset", "-c", str(cpu)]
    probe = subprocess.run(pinned + NO_THP + ["/bin/true"], capture_output=True, timeout=10)
    modes = [("normal", pinned)]
    if not probe.returncode:
        modes.append(("THP disabled", pinned + NO_THP))
    elif b"failed to disable huge pages" in probe.stderr:
        print("Skipping unavailable per-process THP disable", file=sys.stderr)
    else:
        sys.exit(f"THP probe failed: {probe.stderr!r}")

    checks = 0

    def check(name, prefix, dest, limit, error=None, *, short=False):
        nonlocal checks
        args = prefix + [candidate, src, patch, dest, str(limit)]

        def restrict():
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (BLOCK, BLOCK))

        result = subprocess.run(args, capture_output=True, timeout=60,
                                preexec_fn=restrict if short else None)
        status = (1, f"ERR:{error}\n".encode()) if error else (0, b"")
        if short or dest == Path("/dev/full"):
            status = (3, b"")
        if result.stdout or (result.returncode, result.stderr) != status:
            sys.exit(f"{name}: got {result.returncode}, {result.stdout[:100]!r}, {result.stderr[:100]!r}")
        if short:
            if dest.stat().st_size != BLOCK or dest.read_bytes() != next(windows())[3]:
                sys.exit(f"{name}: incorrect prefix on a short write")
        elif dest == Path("/dev/full"):
            pass
        elif not error:
            compare(name, dest)
        elif dest.stat().st_size != len(KEEP) or dest.read_bytes() != KEEP:
            sys.exit(f"{name}: rejection changed the destination")
        checks += 1

    size = fixture(src, patch)
    good = patch.stat().st_size
    # Framing is valid, but the final source COPY crosses into the target.
    bad = build_window(win_ind=1, seg_pos=SOURCE_SIZE - 1, seg_len=1, target_len=2,
                       data=b"", inst=b"\x13\x02", addr=b"\0")
    invalid_empty = build_window(win_ind=1, seg_pos=SOURCE_SIZE + 1, seg_len=0,
                                 target_len=0, data=b"", inst=b"", addr=b"")
    for mode, prefix in modes:
        with out.open("wb") as f:
            f.truncate(size + 1)
        check(mode, prefix, out, size)
        check(f"{mode} short write", prefix, out, size, short=True)
        if Path("/dev/full").exists():
            check(f"{mode} full device", prefix, Path("/dev/full"), size)
        for label, suffix, n, error in (
            ("late COPY", bad, 2, "CrossSegmentCopy"),
            ("empty dictionary beyond EOF", invalid_empty, 0, "InvalidWindowBounds"),
        ):
            out.write_bytes(KEEP)
            with patch.open("ab") as f:
                f.write(suffix)
            check(f"{mode} {label}", prefix, out, size + n, error)
            with patch.open("r+b") as f:
                f.truncate(good)

    # An out-of-cache dictionary is valid. It should select the full source.
    for offset, length in ((SOURCE_SIZE - BLOCK - HISTORY - 1, 1), (0, HISTORY + 1)):
        with patch.open("ab") as f:
            f.write(build_window(win_ind=1, seg_pos=offset, seg_len=length, target_len=0,
                                 data=b"", inst=b"", addr=b""))
        check("outside the retained range", modes[-1][1], out, size)
        with patch.open("r+b") as f:
            f.truncate(good)

    check("patch as destination", pinned, patch, size)
    fixture(src, patch)
    check("source as destination", pinned, src, size)
    fixture(src, patch)
    link.hardlink_to(src)
    check("hard-linked destination", modes[-1][1], link, size)
    compare("original hard link", src)
    # A patch without source copies can require either no padding or enough
    # padding for the whole amount by which the result grows.
    with patch.open("wb") as f:
        f.write(b"\xd6\xc3\xc4\0\0")
        for i in range(33):
            n = 2 * MIB
            data = bytes([i]) * n if i < 8 else bytes([i])
            inst = b"\x09" * (n // 8) if i < 8 else b"\0" + var(n)
            f.write(build_window(win_ind=0, seg_pos=0, seg_len=0, target_len=n,
                                 data=data, inst=inst, addr=b""))
    for source_size in (66 * MIB, 56 * MIB):
        with src.open("wb") as f:
            f.truncate(source_size)
        result = subprocess.run(pinned + [candidate, src, patch, out, str(66 * MIB)],
                                check=True, capture_output=True, timeout=60)
        if result.stdout or result.stderr:
            sys.exit(f"unexpected output with a {source_size}-byte source")
        with out.open("rb") as f:
            for i in range(33):
                if any(f.read(BLOCK) != bytes([i]) * BLOCK for _ in range(2 * MIB // BLOCK)):
                    sys.exit(f"wrong bytes with a {source_size}-byte source")
            if f.read(1):
                sys.exit("extra output after growing a file")
        checks += 1
    print(f"Passed {checks} single-CPU reuse checks on CPU {cpu}, {len(modes)} page modes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        exercise(args.candidate.resolve(), Path(tmp))
