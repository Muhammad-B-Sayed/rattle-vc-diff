#!/usr/bin/env python3
"""Check that a read-ahead hint never substitutes for actual source bytes."""
import argparse
import hashlib
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import build_window, encode_varint as number

MIB = 1 << 20
KEEP = b"existing file"
HEADER = bytes.fromhex("d6 c3 c4 00 04 03") + b"src"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def exercise(program, folder):
    source, patch, result = (folder / x for x in ("old", "patch", "new"))
    randomizer = random.Random(328432)
    # Small source ranges recur at distinct offsets. Some windows revisit
    # data far behind the last hint. There are holes between the ranges.
    windows, targets = [], []
    with source.open("wb") as stream:
        stream.truncate(176 * MIB)
        for i in range(16):
            stream.seek(i * 10 * MIB)
            stream.write(randomizer.randbytes(4096))
    with source.open("rb") as stream:
        for i, block in enumerate((0, 1, 8, 2, 5, 0, 12, 13, 1, 10, 14, 3)):
            start = block * 10 * MIB
            length = (4, 6, 20, 32)[i % 4] * MIB
            # The literal volume forces positioned reads from the patch.
            data = randomizer.randbytes(MIB // 2 + i)
            positions = (0, length - 4096, 0, 211)
            codes = b"\x01" + number(len(data))
            addresses = bytearray()
            answer = bytearray(data)
            for pos in positions:
                stream.seek(start + pos)
                answer.extend(stream.read(4096))
                codes += b"\x13" + number(4096)
                addresses.extend(number(pos))
            extra = (MIB * 2 if i % 4 else MIB - 1) - len(answer)
            codes += b"\x13" + number(extra)
            addresses += number(length + len(answer) - 8089)
            answer.extend((answer[-8089:] * (extra // 8089 + 1))[:extra])
            adler = zlib.adler32(answer)
            opts = dict(win_ind=1, seg_len=length, seg_pos=start, target_len=len(answer),
                        inst=codes, addr=bytes(addresses), data=data)
            windows.append((build_window(**opts, checksum=adler),
                            build_window(**opts, checksum=adler ^ 1)))
            targets.append(answer)
    h = hashlib.sha256()
    for chunk in targets:
        h.update(chunk)
    want = h.digest()
    total = sum(map(len, targets))
    count = 0
    for small in (False, True):
        prefix = [sys.executable, "-B", ROOT / "benchmarks/no-huge-pages.py"] if small else []
        for fault in (None, 1, len(windows) - 1):
            with patch.open("wb") as f:
                f.write(HEADER)
                for k, pair in enumerate(windows):
                    f.write(pair[k == fault])
            for existing in (False, True):
                result.unlink(missing_ok=True)
                if existing:
                    result.write_bytes(KEEP)
                failed = fault is not None
                proc = subprocess.run([*prefix, program, source, patch, result,
                                       "--max-output-bytes", str(total)], capture_output=True, timeout=30)
                if (proc.returncode, proc.stdout, proc.stderr) != (
                        int(failed), b"", b"ERR:ChecksumMismatch\n" if failed else b""):
                    sys.exit(f"read-ahead case {count} exited {proc.returncode}, {proc.stderr[:150]!r}")
                if failed:
                    if (existing and result.read_bytes() != KEEP) or (not existing and os.path.lexists(result)):
                        sys.exit(f"failed read-ahead case {count} changed the destination")
                elif not result.is_file() or digest(result) != want:
                    sys.exit(f"wrong bytes in read-ahead case {count}")
                count += 1
    print(f"{program.name} passed {count} read-ahead and fallback checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        exercise(args.candidate.resolve(), Path(tmp))
