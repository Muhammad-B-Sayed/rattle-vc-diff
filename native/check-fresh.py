#!/usr/bin/env python3
"""Compare fresh output paths with an existing destination on damaged and valid patches."""
import argparse
from collections import Counter
from pathlib import Path
import runpy
import subprocess
import tempfile
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
parity = runpy.run_path(str(HERE/'check-parity.py'))
from oracle.run_diff import decode_vcdiff, VcdiffError, tool_env, TIMEOUT


def check(args, work):
    counts = Counter()
    src, delta, out = [work/item for item in ('source', 'update.vcdiff', 'out')]
    for name, source, patch, want, limit in parity['trials'](args.seed, args.cases):
        try:
            expected, _ = decode_vcdiff(source, patch, profile='v02', capacity=limit)
        except VcdiffError as exc:
            expected = exc.code
        if want is not None and want != expected:
            sys.exit(f'{name}: generator disagrees with oracle')
        for candidate in [args.candidate] + ([args.rattle] if args.rattle else []):
            parity['EXT']['check_cli'](candidate, work, name, source, patch, expected, limit, None)
        out.unlink()
        src.write_bytes(source)
        delta.write_bytes(patch)
        p = subprocess.run([args.candidate, src, delta, out, '--max-output-bytes', str(limit)],
                           stdin=subprocess.DEVNULL, env=tool_env(), capture_output=True, timeout=TIMEOUT)
        failed = isinstance(expected, str)
        message = f'ERR:{expected}\n'.encode() if failed else b''
        if (p.returncode, p.stdout, p.stderr) != (int(failed), b'', message):
            sys.exit(f'{name} cap={limit}: expected {message!r}, got {p.returncode} {p.stderr[:140]!r}')
        if failed:
            if out.exists():
                sys.exit(f'{name}: a rejected patch created output')
        elif out.stat().st_size != len(expected) or out.read_bytes() != expected:
            sys.exit(f'{name}: wrong output bytes')
        if src.read_bytes() != source or delta.read_bytes() != patch:
            sys.exit(f'{name}: modified an input')
        counts[expected if failed else 'ok'] += 1
    print(f'{sum(counts.values())} cases on both fresh and existing paths. {dict(counts)}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, default=HERE/'target/release/rattle-vcdiff-native')
    parser.add_argument('--rattle', type=Path)
    parser.add_argument('--seed', type=int, default=725000)
    parser.add_argument('--cases', type=int, default=1024)
    args = parser.parse_args()
    if args.cases <= 0:
        parser.error('use at least one case')
    with tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp))
