#!/usr/bin/env python3
"""Run the complete single-bit neighborhood of the original and extended patch cases."""
import argparse
from collections import Counter
from pathlib import Path
import resource
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from oracle.run_diff import BUNDLED, TIMEOUT, VcdiffError, decode_vcdiff, read_cases

KEEP = b"unchanged on rejection"


def test(exe, path):
    src, patch, out = (path / name for name in ("source", "patch", "out"))
    counts = Counter()
    for case, source, original in read_cases(BUNDLED, profile="v02"):
        src.write_bytes(source)
        for bit in range(8 * len(original)):
            data = bytearray(original)
            data[bit // 8] ^= 1 << (bit % 8)
            ident = f"{case['id']} bit={bit}"
            try:
                expected, _ = decode_vcdiff(source, bytes(data), allow_cross_segment_copy=False, profile="v02")
                result, status, diagnostic = "ok", 0, b""
            except VcdiffError as exc:
                result, status, diagnostic = exc.code, 1, f"ERR:{exc.code}\n".encode()
                expected = KEEP
            patch.write_bytes(data)
            out.write_bytes(KEEP)
            try:
                p = subprocess.run([exe, src, patch, out], capture_output=True, timeout=TIMEOUT)
            except subprocess.TimeoutExpired:
                sys.exit(f"{ident}: timed out")
            if (p.returncode, p.stdout, p.stderr) != (status, b"", diagnostic):
                sys.exit(f"{ident}: expected {result}, got {p.returncode} {p.stderr[:128]!r}")
            if not out.is_file() or out.stat().st_size != len(expected) or out.read_bytes() != expected:
                sys.exit(f"{ident}: wrong output or overwritten destination")
            counts[result] += 1
    if not counts["ok"] or not counts["InvalidMagic"]:
        sys.exit("incomplete run")
    print(f"Passed {counts.total()} single-bit changes {dict(sorted(counts.items()))}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, type=Path)
    args = parser.parse_args()
    for kind, size in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_AS, 768 << 20),
                       (resource.RLIMIT_FSIZE, 1 << 20)):
        soft, hard = resource.getrlimit(kind)
        if soft == resource.RLIM_INFINITY or soft > size:
            resource.setrlimit(kind, (size, hard))
    with tempfile.TemporaryDirectory() as tmp:
        test(args.candidate.resolve(), Path(tmp))
