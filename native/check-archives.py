#!/usr/bin/env python3
"""Replay the exact Linux release files. Validate every result before reusing disk space."""
import argparse
import csv
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT/'benchmarks'))
from matrix.common import digest, inventory, require
from matrix.prepare import validate
from measure import damage


def compare(args, tmp, writer):
    programs = {'native': args.candidate.resolve()}
    if args.rattle:
        programs['rattle'] = args.rattle.resolve()
    out = tmp/'destination'
    sentinel = b'Previous version'
    for name, expected in inventory().items():
        if (args.cases and name not in args.cases) or (args.small and not name.startswith('inputs/')):
            continue
        folder = args.inputs/name
        validate(folder, expected)
        size = int(expected['target_bytes'])
        for variant in ('patch', 'checked', 'xdelta'):
            original = folder/variant
            bad = tmp/'bad'
            tests = [('valid', original, size, b''),
                     ('short', original, size-1, b'ERR:OutputTooSmall\n')]
            if variant != 'patch':
                damage(original, bad)
                tests.append(('checksum', bad, size, b'ERR:ChecksumMismatch\n'))
            for label, patch, cap, error in tests:
                patch_sha = digest(patch)
                for mode, exe in programs.items():
                    out.unlink(missing_ok=True)
                    if error:
                        out.write_bytes(sentinel)
                    p = subprocess.run([exe, folder/'source', patch, out, str(cap)],
                                       capture_output=True, timeout=300)
                    where = f'{name}/{variant}/{label}/{mode}'
                    require((p.returncode, p.stdout, p.stderr) == (int(bool(error)), b'', error),
                            f'{where}: exit {p.returncode} stdout={p.stdout[:80]} stderr={p.stderr[:180]}')
                    if error:
                        require(out.stat().st_size == len(sentinel) and out.read_bytes() == sentinel,
                                f'{where}: changed output on rejection')
                        answer = error.decode().strip()
                    else:
                        answer = digest(out)
                        require(answer == expected['target_sha256'] and out.stat().st_size == size,
                                f'{where}: wrong output')
                    writer.writerow([name, variant, label, mode, cap, patch_sha, answer])
        print('Passed', name, size, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, default=HERE/'target/release/rattle-vcdiff-native')
    parser.add_argument('--rattle', type=Path)
    parser.add_argument('--inputs', type=Path, default=ROOT/'build/v02')
    parser.add_argument("--small", action="store_true", help="only the 20 standard inputs")
    parser.add_argument('--cases', nargs='+', choices=inventory())
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    os.environ.pop('XDELTA', None)
    with tempfile.TemporaryDirectory(dir=args.report.parent) as tmp:
        report = Path(tmp)/'results.csv'
        with report.open('w', newline='') as output:
            writer = csv.writer(output, lineterminator='\n')
            writer.writerow(['case', 'format', 'test', 'program', 'limit', 'patch_sha256', 'answer'])
            compare(args, Path(tmp), writer)
        report.replace(args.report)
