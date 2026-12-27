#!/usr/bin/env python3
"""Check dense file execution against independently assembled bytes and xdelta3."""

import argparse
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import build_window, encode_varint as var

HEADER = b"\xd6\xc3\xc4\0\0"
CHUNK = 511 * 4096


def window(source, offset, kind):
    """Encode only SELF addresses. Build the answer without decoding any opcode."""
    rng = random.Random(3284 + offset)
    data, codes, addresses, target = (bytearray() for _ in range(4))
    length = len(source) - offset

    def add(n):
        literal = rng.randbytes(n)
        codes.extend(bytes([n + 1]) if n <= 17 else b"\x01" + var(n))
        data.extend(literal)
        target.extend(literal)

    def run(n):
        value = rng.randrange(256)
        codes.extend(b"\x00" + var(n))
        data.append(value)
        target.extend(bytes([value]) * n)

    def read(pos, n):
        codes.extend(b"\x13" + var(n))
        addresses.extend(var(pos - offset))
        target.extend(source[pos:pos+n])

    def back(pos, n):
        codes.extend(b"\x13" + var(n))
        addresses.extend(var(length + pos))
        seed = target[pos:pos+n]
        copies, tail = divmod(n, len(seed))
        target.extend(seed * copies + seed[:tail])

    def pad(stop):
        # 49,500 ADDs and 9,900 each of source COPY, target COPY and RUN per window.
        for _ in range(3300):
            for _ in range(5):
                add(rng.randrange(1, 18))
            read(rng.randrange(offset, len(source) - 16), 17)
            back(len(target) - rng.randrange(1, 30), rng.randrange(4, 38))
            run(rng.randrange(131, 449))
        run(stop - len(target))

    if kind == "sparse":
        # One literal tile spans two boundaries. Finish on an exact chunk.
        add(29)
        back(0, 3 * CHUNK - 29)
    elif kind == "history":
        pad(CHUNK - 30)
        add(17)
        back(len(target) - 17, 277)  # tile resumes at phase 13
        pad(2 * CHUNK - 29)
        read(CHUNK - 7, 97)  # source runs out first
        back(CHUNK - 31, 79)  # history straddles two earlier chunks
        pad(3 * CHUNK - 41)
        read(3 * CHUNK - 13, 31)
        # BACK starts in a source copy and overlaps its own output.
        back(len(target) - 31, 301)
        read(len(source) - 53, 53)
    else:
        pad(CHUNK - 11)
        add(103)
        pad(2 * CHUNK - 7)
        read(2 * CHUNK - 53, 118)  # destination runs out first
        back(CHUNK - 9, 65)
        pad(3 * CHUNK - 19)
        run(56)  # only 37 bytes beyond the final boundary belong in output

    encoded = build_window(win_ind=1, seg_pos=offset, seg_len=length, target_len=len(target),
                           inst=bytes(codes), addr=bytes(addresses), data=bytes(data))
    return encoded, target, len(codes)


def exercise(candidate, directory, reference):
    src, patch, out = (directory / name for name in ("source", "patch", "out"))
    source = random.Random(722).randbytes(3 * CHUNK + 73)
    src.write_bytes(source)
    a = window(source, 37, "history")
    b = window(source, 4111, "crossings")
    sparse = window(source, 123, "sparse")
    invalid = build_window(win_ind=0, seg_pos=0, seg_len=0, target_len=1,
                           inst=b"\x13\x01", addr=b"\x00", data=b"")
    cpus = sorted(os.sched_getaffinity(0))
    widths = sorted({1, min(2, len(cpus)), min(4, len(cpus))})
    checks = 0

    def check(label, width, expected, limit=None, error=None):
        nonlocal checks
        args = [candidate, src, patch, out]
        if limit is not None:
            args.append(str(limit))
        result = subprocess.run(args, capture_output=True, timeout=20,
                                preexec_fn=lambda: os.sched_setaffinity(0, cpus[:width]))
        status = (1, f"ERR:{error}\n".encode()) if error else (0, b"")
        if result.stdout or (result.returncode, result.stderr) != status:
            sys.exit(f"{label} ({width} CPUs): exit {result.returncode}, stderr {result.stderr[:160]!r}")
        actual = out.read_bytes()
        if actual != expected:
            first = next((i for i, (x, y) in enumerate(zip(expected, actual)) if x != y),
                         min(len(expected), len(actual)))
            sys.exit(f"{label} ({width} CPUs): first difference at byte {first}, "
                     f"got {len(actual)} bytes, expected {len(expected)}")
        checks += 1

    for name, windows in [("sparse", [sparse]), ("dense", [a, b]), ("mixed", [b, sparse, a])]:
        body = HEADER + b"".join(w[0] for w in windows)
        target = b"".join(w[1] for w in windows)
        patch.write_bytes(body)
        out.unlink(missing_ok=True)
        if reference:
            env = os.environ.copy()
            env.pop("XDELTA", None)
            subprocess.run([reference, "-d", "-q", "-D", "-R", "-s", src, patch, out],
                           check=True, env=env, timeout=20)
            if out.read_bytes() != target:
                sys.exit(f"{name}: xdelta3 disagrees with the expected bytes")
        for width in widths:
            # A successful decode must remove any stale suffix.
            with out.open("wb") as f:
                f.truncate(len(target) + 19)
            check(name, width, target, len(target) if width == 1 else None)
        prior = b"preserve this file"
        out.write_bytes(prior)
        check(name + " short", 1, prior, len(target) - 1, "OutputTooSmall")
        patch.write_bytes(body + invalid)
        check(name + " late", widths[-1], prior, error="InvalidAddress")
        print(f"{name}: {len(target)} bytes, {sum(w[2] for w in windows)} instruction bytes")

        if name == "dense":
            # The source must remain readable until the last dictionary read.
            out.unlink()
            out.hardlink_to(src)
            check("alias late", 1, source, error="InvalidAddress")
            patch.write_bytes(body)
            check("alias", widths[-1], target)
            if src.read_bytes() != target:
                sys.exit("linked source did not receive the result")
            out.unlink()
            src.write_bytes(source)
    print(f"Passed {checks} candidate checks with CPU counts {widths}, xdelta3={bool(reference)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, default=ROOT / "build/verified/scalar")
    parser.add_argument("--xdelta3", type=Path)
    args = parser.parse_args()
    pinned = ROOT / "build/references/xdelta3"
    with tempfile.TemporaryDirectory() as tmp:
        exercise(args.candidate.resolve(), Path(tmp), args.xdelta3 or (pinned if pinned.exists() else None))
