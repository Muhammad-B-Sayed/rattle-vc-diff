#!/usr/bin/env python3
"""Exercise the extracted Linux package against partial files and both real encoders."""
import argparse
from collections import Counter
from pathlib import Path
import random
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import BUNDLED, VcdiffError, decode_vcdiff, read_cases, tool_env

KEEP = b"keep this file unchanged on rejection"
PROGRAMS = ("rattle-vcdiff", "rattle-vcdiff-avx2", "rattle-vcdiff-avx512")


def fragments(profile="v01"):
    for case, source, patch in read_cases(BUNDLED, profile=profile):
        for end in range(len(patch)):
            yield "prefix", f"{case['id']} cut at {end}", source, patch[:end]
        if "ok" in case["expected"]:
            for byte in range(256):
                yield "suffix", f"{case['id']} plus {byte}", source, patch + bytes([byte])


def updates():
    rng = random.Random(20261226)
    for size in (1, 2, 3, 4, 5, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129,
                 255, 256, 257, 4095, 4096, 4097, 16383, 16384, 16385,
                 65535, 65536, 65537, 1048575, 1048576, 1048577, 8388609):
        old = rng.randbytes(size)
        pivot = size // 2
        yield f"edit {size}", old, old[:pivot] + bytes([old[pivot] ^ 255]) + old[pivot+1:]
        yield f"rotate {size}", old, old[pivot:] + old[:pivot]
        yield f"repeat {size}", old, (b"\0\xffabc" * (size // 5 + 1))[:size]


def check(programs, folder, profile="v01"):
    src, delta, out, target = (folder / n for n in ("old", "delta", "out", "new"))
    counts = Counter()

    def apply(group, label, expected, error=None, limit=None):
        args = [] if limit is None else [str(limit)]
        diagnostic = f"ERR:{error}\n".encode() if error else b""
        for program in programs:
            out.write_bytes(KEEP)
            p = subprocess.run([program, src, delta, out, *args], capture_output=True, timeout=15)
            if (p.returncode, p.stdout, p.stderr) != (int(bool(error)), b"", diagnostic):
                sys.exit(f"{program.name} {label} {args} expected {error or 'success'}, "
                         f"got {p.returncode}, {p.stderr[:120]!r}")
            if not out.is_file() or out.read_bytes() != (KEEP if error else expected):
                sys.exit(f"{program.name} {label} {args} wrong output or changed destination")
            counts[group] += 1

    # Cutting precisely between windows can produce a valid shorter patch.
    for group, name, original, partial in fragments(profile):
        src.write_bytes(original)
        delta.write_bytes(partial)
        try:
            result, _ = decode_vcdiff(original, partial, profile=profile)
        except VcdiffError as e:
            apply(group + " rejected", name, None, e.code)
        else:
            apply(group + " decoded", name, result)
    print(dict(counts), flush=True)

    refs = ROOT / "build/references"
    for label, original, new in updates():
        src.write_bytes(original)
        target.write_bytes(new)
        for encoder, cmd in (
            ("xdelta3", [refs / "xdelta3", "-e", "-D", "-S", "none", "-A", "-n",
                         "-s", src, target, delta]),
            ("open-vcdiff", [refs / "vcdiff", "encode", f"--dictionary={src}",
                             f"--target={target}", f"--delta={delta}", "--target_matches"]),
        ):
            delta.unlink(missing_ok=True)
            subprocess.run(cmd, env=tool_env(), timeout=30, check=True)
            if not delta.is_file() or delta.stat().st_size <= 5:
                sys.exit(f"Missing patch for {encoder} {label}")
            apply(encoder + " exact", encoder + " " + label, new, limit=len(new))
            apply(encoder + " short", encoder + " " + label, None, "OutputTooSmall", len(new)-1)
    print(f"Passed {counts.total()} checks on {len(programs)} executables. {dict(counts)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("v01", "v02"), default="v01")
    parser.add_argument("bin_dir", type=Path, help="bin directory of the extracted release")
    parser.add_argument("--avx512", action="store_true", help="include AVX-512 on a supported CPU")
    args = parser.parse_args()
    names = PROGRAMS if args.avx512 else PROGRAMS[:2]
    with tempfile.TemporaryDirectory() as tmp:
        check([args.bin_dir.resolve() / name for name in names], Path(tmp), args.profile)
