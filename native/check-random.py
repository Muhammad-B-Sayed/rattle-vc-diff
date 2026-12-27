#!/usr/bin/env python3
"""Compare a native build with a Linux Rattle build on fresh multi-window patches."""
import argparse
from collections import Counter
import os
from pathlib import Path
import random
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
make_window = runpy.run_path(str(ROOT / 'scripts/check-random.py'))['make_window']
KEEP = b'previous file'


def check(args, work):
    source, patch, output = (work / name for name in ('source', 'patch', 'output'))
    flags, codes, references = Counter(), Counter(), Counter()
    for seed in range(args.seed, args.seed + args.cases):
        rng = random.Random(seed)
        old = rng.randbytes(rng.randrange(32768, 65536))
        target = bytearray()
        delta = bytearray.fromhex('d6c3c40000')
        prior = False
        for _ in range(rng.randint(1, 6)):
            flag = rng.choice([0, 1, 2] if len(target) >= 16388 else [0, 1])
            flags[flag] += 1
            prior |= flag == 2
            window, expected = make_window(rng, flag, (b'', old, target)[flag], codes)
            target.extend(expected)
            delta.extend(window)
        source.write_bytes(old)
        patch.write_bytes(delta)
        output.unlink(missing_ok=True)
        ref = ROOT / 'build/references'
        cmd = ([ref / 'vcdiff', 'decode', f'--dictionary={source}', f'--delta={patch}', f'--target={output}']
               if prior else [ref / 'xdelta3', '-d', '-q', '-D', '-R', '-s', source, patch, output])
        proc = subprocess.run(cmd, capture_output=True, timeout=15)
        if proc.returncode or output.read_bytes() != target:
            raise SystemExit(f'Seed {seed}, {cmd[0].name} disagreed. {proc.stderr[:180]!r}')
        references[cmd[0].name] += 1
        for tool in (args.rattle, args.candidate):
            for short in (1, 0):
                output.write_bytes(KEEP)
                proc = subprocess.run([tool, source, patch, output, str(len(target) - short)],
                                      capture_output=True, timeout=15)
                error = b'ERR:OutputTooSmall\n' if short else b''
                if ((proc.returncode, proc.stdout, proc.stderr) != (short, b'', error)
                        or output.read_bytes() != (KEEP if short else target)):
                    raise SystemExit(f'Seed {seed}, {tool}, short={short}, {proc.returncode}, {proc.stderr[:180]!r}')
    print(f'{args.cases} patches from seed {args.seed}, {2 * args.cases} checks per build')
    print(f'{dict(references)} reference decodes, windows by flag {dict(flags)}, {len(codes)} distinct opcodes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, default=ROOT / 'native/target/release/rattle-vcdiff-native')
    parser.add_argument('--rattle', type=Path, default=ROOT / 'build/verified/scalar')
    parser.add_argument('--seed', type=int, default=20261227)
    parser.add_argument('--cases', type=int, default=4096)
    args = parser.parse_args()
    if args.cases < 1:
        parser.error('Use a positive case count')
    os.environ.pop('XDELTA', None)
    with tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp))
