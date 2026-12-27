#!/usr/bin/env python3
"""Exercise the file paths with valid layouts, late errors, and reused output names."""
import argparse
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import build_window, encode_varint as var

MIB = 1 << 20
KEEP = b"existing output"
HEADER = bytes.fromhex("d6 c3 c4 00 04") + var(8) + b"\0old/new"
MISMATCH = "ChecksumMismatch"
SHORT = "OutputTooSmall"


def fixture(folder, large):
    rng = random.Random(981231)
    source = folder / "source"
    target = folder / "target"
    total = 72 if large else 12
    unit = 8 if large else 4
    original = rng.randbytes(2 * MIB + 1701)
    with source.open("wb") as old:
        for i in range(0, total, unit):
            old.seek(i * MIB + 13)
            old.write(original)
        old.truncate(total * MIB)
    windows = []
    with target.open("wb") as expected:
        for i in range(0, total, unit):
            # The large case sends a 4 MiB+ patch to a fresh parallel writer.
            data = rng.randbytes(512 * 1024 if large else 173)
            codes = bytearray(b"\x01" + var(len(data)))
            addresses = bytearray()
            answer = bytearray(data)
            for width in (1, 2, 3, 4, 5, 6, 7, 8, 9, 13, 15, 16, 17):
                # End the source slice at a bucket boundary and at source EOF.
                for stop in (65536, len(original)):
                    codes += b"\x13" + var(width)
                    addresses += var(stop - width)
                    answer += original[stop - width:stop]
            # Cross both bucket and direct-read thresholds, jump backwards and
            # finish with a chain of two overlapping copies from this window.
            for address, size in [(65533, 13), (0, 32767), (95082, 32768),
                                  (2012, 65537), (len(original) - 1, 1)] + [
                                      (rng.randrange(len(original)-27), 27) for _ in range(8000)]:
                codes += b"\x13" + var(size)
                addresses += var(address)
                answer += original[address:address+size]
            for distance, count in [(93, 113), (677, unit*MIB - len(answer) - 113)]:
                codes += b"\x13" + var(count)
                addresses += var(len(original) + len(answer) - distance)
                seed = answer[-distance:]
                answer += (seed * (count // distance + 1))[:count]
            expected.write(answer)
            args = dict(win_ind=1, seg_len=len(original), seg_pos=i*MIB + 13,
                        target_len=len(answer), data=data, inst=bytes(codes), addr=bytes(addresses))
            adler = zlib.adler32(answer)
            good = build_window(**args, checksum=adler)
            bad = build_window(**args, checksum=adler ^ 1)
            corrupt = build_window(**(args | {"data": bytes([data[0] ^ 1]) + data[1:]}), checksum=adler)
            windows.append((good, bad, corrupt))
    return source, target, windows


def exercise(candidate, folder, large):
    src, expected, windows = fixture(folder, large)
    patch = folder / "patch"
    out = folder / "output"
    size = expected.stat().st_size
    limit = ["--max-output-bytes", str(size)]
    valid = [w[0] for w in windows]
    bad = valid[:-1] + [windows[-1][1]]
    both = [windows[0][2]] + bad[1:]
    invalid = build_window(win_ind=0, seg_len=0, seg_pos=0, target_len=1,
                           data=b"", inst=b"\x13\x01", addr=b"\0", checksum=1)
    count = 0

    def run(parts, error=None, exists=False, prefix=(), args=limit, alias=None):
        nonlocal count
        count += 1
        out.unlink(missing_ok=True)
        patch.write_bytes(HEADER + b"".join(parts))
        if alias == "source":
            out.hardlink_to(src)
        elif alias == "symlink":
            out.symlink_to(src)
        elif alias == "patch":
            out.hardlink_to(patch)
        elif alias == "dangling":
            out.symlink_to(folder / "missing")
        elif exists:
            out.write_bytes(KEEP)
        before = out.lstat() if os.path.lexists(out) else None
        actual = subprocess.run([*prefix, candidate, src, patch, out, *args],
                                capture_output=True, timeout=40)
        diagnostic = f"ERR:{error}\n".encode() if error else b""
        if (actual.returncode, actual.stdout, actual.stderr) != (int(bool(error)), b"", diagnostic):
            sys.exit(f"checked {large=} case {count}, {args}, {alias=} expected {error}, "
                     f"got {actual.returncode} {actual.stderr[:150]!r}")
        if error:
            if before is None:
                if os.path.lexists(out):
                    sys.exit(f"case {count} left a failed output")
            elif not os.path.samestat(before, out.lstat()) or before.st_size != out.lstat().st_size:
                sys.exit(f"case {count} changed destination")
            if exists and out.read_bytes() != KEEP:
                sys.exit(f"case {count} changed existing contents")
            if alias == "dangling" and out.exists():
                sys.exit("created the target of a dangling link")
            if patch.read_bytes() != HEADER + b"".join(parts):
                sys.exit("changed patch bytes")
        else:
            subprocess.run(["cmp", "--", expected, out], check=True, timeout=15)

    one = ["taskset", "-c", str(min(os.sched_getaffinity(0)))]
    small = [sys.executable, "-B", ROOT / "benchmarks/no-huge-pages.py"]
    for prefix in ([], one + small):
        run(valid, prefix=prefix)
        run(valid, prefix=prefix, args=(), error=SHORT if large else None)
        run(bad, MISMATCH, prefix=prefix)
        run(both, MISMATCH, prefix=prefix, exists=True)
        run([invalid] + bad[1:], "InvalidAddress", prefix=prefix)
        run(both[:-1] + [invalid], MISMATCH, prefix=prefix)
        run(bad, SHORT, prefix=prefix, args=[str(size - 1)])
        run(both, MISMATCH, prefix=prefix, args=[str(size - 1)])
    if large:
        # Earlier layout and checksum errors still win on a new path even
        # if a later worker finishes first or the file ends mid-header.
        run(both[:-1] + [invalid], MISMATCH, prefix=small)
        run(valid[:-1] + [valid[-1][:-1]], "Truncated", prefix=small)
    for alias in ("source", "symlink", "dangling", "patch"):
        run(bad, MISMATCH, alias=alias)
    # The preceding aliases must have left the source usable.
    run(valid, exists=True)
    run(valid, alias="patch")
    run(valid, alias="source")
    return count


def flush_fixture(candidate, folder):
    """Force two intermediate flushes and a later copy from each flushed prefix."""
    src, patch, out = (folder / s for s in ("dictionary", "change", "result"))
    with src.open("wb") as old:
        old.write(b"ABCD")
        old.truncate(80 * MIB)
    k = 131072
    # Zero-length ADD, RUN and valid COPY still consume their arguments.
    codes = bytearray(b"\x01\0\0\0\x13\0")
    addresses = bytearray(b"\0")
    data = bytearray(b"!")
    answer = bytearray()
    for block in range(2):
        # The last reference in this group flushes the queue just before
        # the following COPY. Its seed crosses the previous COPY and RUN.
        codes += b"\x14" * (k - 1)
        addresses += bytes(k - 1)
        answer += b"ABCD" * (k - 1)
        codes += b"\0\x02\x14\x13" + var(137)
        addresses += b"\0"
        data.append(113 + block)
        answer += bytes([113 + block]) * 2 + b"ABCD"
        addresses += var(4 + len(answer) - 6)
        answer += (answer[-6:] * 23)[:137]
    # Flush the *backward* queue too. The first COPY repeats the last four
    # bytes and each subsequent copy sees the bytes its predecessor produced.
    codes += b"\x24" * (k + 1)
    addresses += b"\x04" * (k + 1)
    answer += answer[-4:] * (k + 1)
    codes += b"\0" + var(MIB)
    answer += b"Z" * MIB
    data += b"Z"
    args = dict(win_ind=1, seg_len=4, seg_pos=0, target_len=len(answer), data=bytes(data),
                inst=bytes(codes), addr=bytes(addresses))
    end = build_window(**args, checksum=zlib.adler32(answer))
    # A second window larger than the patch streaming threshold. Its checksum
    # is independent of the preceding window and of incidental read size.
    payload = random.Random(51645).randbytes(4 * MIB + 19)
    start = build_window(win_ind=0, seg_len=0, seg_pos=0, target_len=len(payload), data=payload,
                         inst=b"\x01" + var(len(payload)), addr=b"", checksum=zlib.adler32(payload))
    expected = payload + answer
    broken = build_window(**args, checksum=zlib.adler32(answer) ^ 1)
    count = 0
    for prefix in ([], [sys.executable, "-B", ROOT / "benchmarks/no-huge-pages.py"]):
        for first, last, status in [(start, end, ""), (start, broken, MISMATCH),
                                    (start, end[:-1], "Truncated"),
                                    (start, end[:1] + b"\x80" * 100 + end[1:], ""),
                                    (start, end[:1] + b"\x80" * 100 + broken[1:], MISMATCH)]:
            out.unlink(missing_ok=True)
            patch.write_bytes(HEADER + first + last)
            proc = subprocess.run([*prefix, candidate, src, patch, out], capture_output=True, timeout=40)
            want = f"ERR:{status}\n".encode() if status else b""
            if (proc.returncode, proc.stdout, proc.stderr) != (int(bool(status)), b"", want):
                sys.exit(f"flush case {count}: expected {status}, got {proc.returncode}, {proc.stderr!r}")
            if out.exists() == bool(status) or (not status and out.read_bytes() != expected):
                sys.exit(f"flush case {count}: wrong output or trial left behind")
            count += 1
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        passed = flush_fixture(args.candidate.resolve(), Path(tmp))
    for large in (False, True):
        with tempfile.TemporaryDirectory() as tmp:
            passed += exercise(args.candidate.resolve(), Path(tmp), large)
    print(f"Passed {passed} checksummed file and error-order checks")
