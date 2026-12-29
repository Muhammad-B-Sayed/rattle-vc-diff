#!/usr/bin/env python3
"""Stream bounded v02 oracle cases to the ignored Rust python_parity test.

From native/, run cargo test --test property -- --ignored --exact python_parity
Use VCDIFF_SEED and VCDIFF_CASES_COUNT to replay or extend the random portion.
Set VCDIFF_RATTLE to an absolute Linux release path to check that CLI as well.
"""

import argparse
from collections import Counter
from pathlib import Path
import random
import runpy
import struct
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import VcdiffError, decode_vcdiff, encode_varint

EXT = runpy.run_path(str(ROOT / "scripts/check-extensions.py"))
make_window = runpy.run_path(str(ROOT / "scripts/check-random.py"))["make_window"]


def mutate(rng, patch):
    pos = rng.randrange(len(patch))
    op = rng.randrange(5)
    if op == 0:
        return patch[:pos]
    if op == 1:
        return patch[:pos] + patch[pos + 1:]
    if op == 2:
        return patch[:pos] + rng.randbytes(rng.randint(1, 8)) + patch[pos:]
    if op == 3:
        return patch + rng.randbytes(rng.randint(1, 12))
    return patch[:pos] + bytes([patch[pos] ^ (1 << rng.randrange(8))]) + patch[pos + 1:]


def trials(seed, count):
    # Exercise errors in fixed cases at their stated capacity before mutating
    # fresh patches. An explicit limit also bounds Python's allocation on damage.
    for group in (EXT["fixed_cases"](), EXT["generated_cases"]()):
        for name, src, patch, want, cap in group:
            if cap is None:
                cap = len(want) + 37 if isinstance(want, bytes) else 65537
            yield name, src, patch, want, cap

    codes = Counter()
    for index in range(seed, seed + count):
        rng = random.Random(index)
        source = rng.randbytes(32768)
        meta = rng.randbytes(rng.choice([0, 3, 127, 128, 255]))
        app = EXT["APP"] + b"\x80" * rng.randrange(9) + encode_varint(len(meta)) + meta
        patch = bytearray(rng.choice([EXT["HEADER"], app]))
        target = bytearray()
        for _ in range(rng.randint(1, 2)):
            flag = rng.choice([0, 1, 2] if len(target) >= 16388 else [0, 1])
            checked = rng.getrandbits(1)
            plain, output = make_window(rng, flag, (b"", source, target)[flag],
                                        codes, patch if checked else None)
            if not checked:
                patch.extend(plain)
            target.extend(output)
        patch = bytes(patch)
        cap = len(target) + rng.randint(1, 127)
        yield f"seed={index} valid", source, patch, bytes(target), cap
        yield f"seed={index} short", source, patch, "OutputTooSmall", len(target) - 1
        for change in range(4):
            damaged = mutate(rng, patch)
            limit = rng.choice([0, len(target) - 1, cap]) if change == 0 else cap
            yield f"seed={index} mutation={change}", source, damaged, None, limit
    print(f"{count} seeds starting at {seed}, {len(codes)} distinct random opcodes", file=sys.stderr)


def stream(args, work):
    counts = Counter()
    out = sys.stdout.buffer
    for name, src, patch, want, cap in trials(args.seed, args.cases):
        try:
            result, _ = decode_vcdiff(src, patch, profile="v02", capacity=cap)
        except VcdiffError as exc:
            result = exc.code
        if want is not None and result != want:
            sys.exit(f"{name} capacity={cap}: Python disagrees with expected result")
        if args.rattle:
            EXT["check_cli"](args.rattle, work, name, src, patch, result, cap, None)
        error = result if isinstance(result, str) else ""
        fields = (name.encode(), src, patch, error.encode(), b"" if error else result)
        out.write(struct.pack("<6I", cap, *map(len, fields)))
        for field in fields:
            out.write(field)
        counts[error or "ok"] += 1
    out.write(struct.pack("<I", 0xffffffff))
    print(f"{sum(counts.values())} oracle records {dict(counts)}", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--cases", type=int, required=True)
    parser.add_argument("--rattle", type=Path)
    args = parser.parse_args()
    if args.cases < 1 or sys.stdout.isatty():
        parser.error("use a positive case count and pipe the binary records to a reader")
    with tempfile.TemporaryDirectory() as tmp:
        stream(args, Path(tmp))
