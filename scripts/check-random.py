#!/usr/bin/env python3
"""Generate valid multi-window patches after the build. Check every byte independently."""
import argparse
from collections import Counter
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

SIZES = (1, 2, 3, 4, 6, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129, 255, 256, 511, 513, 4097)
KEEP = b"original contents"


def make_window(rng, flag, original, seen, checked_patch=None):
    offset = rng.randrange(len(original) // 2 + 1)
    dictionary = original[offset:len(original) - rng.randrange(len(original) // 4 + 1)]
    length = len(dictionary)
    target, data, codes, addrs = (bytearray() for _ in range(4))
    near = [0] * 4
    same = [0] * 768
    cursor = 0

    def add(n):
        literal = rng.randbytes(n)
        data.extend(literal)
        target.extend(literal)

    def copy(mode, n):
        nonlocal cursor
        here = length + len(target)
        # An address must leave space for every requested source byte.
        # A target copy can expand its seed by reading bytes it just wrote.
        if mode >= 6:
            low = rng.randrange(256)
            bank = (mode - 6) * 256
            addr = same[bank + low]
            if addr < length < addr + n:
                low = next(i for i in range(256) if not same[bank+i])
                addr = 0
            addrs.append(low)
        else:
            base = near[mode-2] if mode >= 2 else 0
            if base + n <= length and rng.getrandbits(1):
                addr = rng.randint(base, length - n)
            else:
                addr = rng.randint(max(base, length, here - rng.choice(SIZES)), here - 1)
            addrs.extend(var(here - addr if mode == 1 else addr - base))
        near[cursor] = addr
        cursor = (cursor + 1) % 4
        same[addr % 768] = addr
        if addr < length:
            part = dictionary[addr:addr+n]
            if len(part) != n:
                raise ValueError("generator crossed source boundary")
        else:
            seed = target[addr-length:addr-length+n]
            part = (seed * ((n + len(seed) - 1) // len(seed)))[:n]
        target.extend(part)

    # A nonempty target prefix makes all 256 code choices possible.
    codes.extend(b"\x01" + var(257))
    add(257)
    for _ in range(rng.randint(12, 96)):
        opcode = rng.choice((rng.randrange(256), rng.randrange(256), 0, 1, 19))
        seen[opcode] += 1
        codes.append(opcode)
        if opcode in (0, 1):
            n = rng.choice(SIZES)
            codes.extend(var(n))
            if opcode:
                add(n)
            else:
                byte = rng.randbytes(1)
                data.extend(byte)
                target.extend(byte * n)
        elif opcode <= 18:
            add(opcode - 1)
        elif opcode <= 162:
            mode, slot = divmod(opcode - 19, 16)
            n = slot + 3
            if slot == 0:
                n = rng.choice(SIZES)
                codes.extend(var(n))
            copy(mode, n)
        elif opcode <= 234:
            mode, slot = divmod(opcode - 163, 12)
            add(1 + slot // 3)
            copy(mode, 4 + slot % 3)
        elif opcode <= 246:
            mode, slot = divmod(opcode - 235, 4)
            add(slot + 1)
            copy(6 + mode, 4)
        else:
            copy(opcode - 247, 4)
            add(1)
    sections = dict(win_ind=flag, seg_pos=offset, seg_len=length, target_len=len(target),
                    data=bytes(data), inst=bytes(codes), addr=bytes(addrs))
    if checked_patch is not None:
        checked_patch.extend(build_window(**sections, checksum=zlib.adler32(target)))
    window = build_window(**sections)
    return window, target


def run(args, work):
    src, patch, out = [work / name for name in ("source", "patch", "output")]
    opcodes, flags = Counter(), Counter()
    references = Counter()
    checks = 0
    for index in range(args.start, args.start + args.cases):
        seed = args.seed + index
        rng = random.Random(seed)
        source = rng.randbytes(rng.randrange(32768, 65536))
        target = bytearray()
        delta = bytearray.fromhex("d6c3c40000")
        stamped = None
        if args.checked:
            meta = (seed % 2**64).to_bytes(8, "big")
            stamped = bytearray(b"\xd6\xc3\xc4\0\x04\x08" + meta)
        prior = False
        for _ in range(rng.randint(1, 6)):
            flag = rng.choice([0, 1, 2] if len(target) >= 16388 else [0, 1])
            flags[flag] += 1
            prior |= flag == 2
            segment = (b"", source, target)[flag]
            window, expected = make_window(rng, flag, segment, opcodes, stamped)
            target.extend(expected)
            delta.extend(window)
        patch.write_bytes(delta)
        src.write_bytes(source)
        out.unlink(missing_ok=True)
        if prior:
            cmd = [ROOT / "build/references/vcdiff", "decode", f"--dictionary={src}",
                   f"--delta={patch}", f"--target={out}"]
        else:
            cmd = [ROOT / "build/references/xdelta3", "-d", "-q", "-D", "-R", "-s", src, patch, out]
        ref = subprocess.run(cmd, capture_output=True, timeout=15)
        if ref.returncode or not out.exists() or out.read_bytes() != target:
            sys.exit(f"seed {seed}, reference {cmd[0]} disagreed: {ref.stderr[:180]!r}")
        references[cmd[0].name] += 1
        if stamped is not None:
            patch.write_bytes(stamped)
        for name in ("scalar", "avx2", "avx512"):
            for short in (1, 0):
                out.write_bytes(KEEP)
                proc = subprocess.run([args.bin_dir / name, src, patch, out,
                                       str(len(target) - short)], capture_output=True, timeout=15)
                error = b"ERR:OutputTooSmall\n" if short else b""
                if (proc.returncode != short or proc.stdout or proc.stderr != error
                        or not out.exists() or out.read_bytes() != (KEEP if short else target)):
                    sys.exit(f"seed {seed}, {name}, short={short}, exit {proc.returncode}, {proc.stderr!r}")
                checks += 1
    print(f"seeds {args.seed + args.start} through {seed}: {checks} candidate checks passed")
    print(f"{dict(references)} reference decodes, {dict(flags)} windows by flag")
    print(f"{len(opcodes)} distinct random opcodes in {sum(opcodes.values())} choices")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, default=ROOT / "build/verified")
    parser.add_argument("--checked", action="store_true", help="add application metadata and window checksums after reference decoding")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--cases", type=int, default=4096)
    parser.add_argument("--start", type=int, default=0)
    args = parser.parse_args()
    if args.cases < 1:
        parser.error("choose a positive case count")
    os.environ.pop("XDELTA", None)
    with tempfile.TemporaryDirectory() as tmp:
        run(args, Path(tmp))
