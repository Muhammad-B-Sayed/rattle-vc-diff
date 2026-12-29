#!/usr/bin/env python3
"""Recompute per-case medians and paired ratios from native/measure.py CSV files."""
import argparse
from collections import defaultdict
import csv
import gzip
import json
from pathlib import Path
from statistics import median, geometric_mean
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'benchmarks'))
from matrix.common import inventory, require


def recheck(path, cases, results_out):
    compressed = path.suffix == '.gz'
    name = path.with_suffix('') if compressed else path
    meta = json.loads(name.with_suffix('.json').read_text())
    samples = defaultdict(lambda: defaultdict(list))
    patches = {}
    with (gzip.open(path, 'rt', newline='') if compressed else path.open(newline='')) as stream:
        for row in csv.DictReader(stream):
            case, fmt, key = row['case'], row['format'], row['decoder']
            require(case in cases and key in meta['binaries'] and fmt in ('plain','checked','xdelta'),
                    f'{path}: unknown input or program')
            sha = row['patch_sha256']
            require(patches.setdefault((case,fmt), sha) == sha, 'different patches in one comparison')
            require((sha == cases[case]['patch_sha256']) == (fmt == 'plain'), 'unexpected patch')
            status = row['ns']
            if status in ('reject', 'ignored_checksum'):
                require(key not in ('native','rattle') and not row['target_sha256'], 'invalid rejection')
            else:
                require(int(status)>0 and row['target_sha256'] == cases[case]['target_sha256'],
                        f'{case} {fmt} {key}: wrong output or time')
                status = int(status)
            samples[case, fmt, key][int(row['round'])].append(status)
    totals = defaultdict(list)
    rounds = set(range(meta['rounds']))
    require(rounds and patches, 'empty timing series')
    names = meta.get('cases', [key for key in cases if key.startswith('inputs/')])
    formats = meta.get('formats', ['plain', 'checked'])
    require(set(patches) == {(case, fmt) for case in names for fmt in formats}, 'incomplete suite')
    for case, fmt in sorted(patches):
        results = {}
        for key in meta['binaries']:
            data = samples[case, fmt, key]
            if dict(data) == {-1: ['ignored_checksum']}:
                require(fmt != 'plain', 'unexpected checksum control')
                continue
            require(set(data)==rounds, f'{case} {fmt} {key}: missing round')
            if all(vals == ['reject'] for vals in data.values()):
                continue
            widths = {len(v) for v in data.values()}
            require(widths == {meta.get('iterations', 7 if meta['mode']=='memory' else 1)},
                    'inconsistent samples')
            values = [n for row in data.values() for n in row]
            require(all(isinstance(n, int) for n in values), 'inconsistent acceptance')
            results[key] = median(values)
        for key, other in results.items():
            if key != 'native':
                ratio = other / results['native']
                totals[fmt,key].append(ratio)
                results_out.append([path.parent.name, name.stem, case, fmt, key,
                                     results['native'], other, f'{ratio:.6f}'])
    for (fmt, key), xs in totals.items():
        print(path.parent.name, name.stem, fmt, key, f'{geometric_mean(xs):.4f}x',
              f'{sum(x>1 for x in xs)}/{len(xs)}', f'worst {min(xs):.3f}x')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv', type=Path, nargs='+')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    results = []
    for path in args.csv:
        recheck(path, inventory(), results)
    if args.out:
        with args.out.open('w', newline='') as stream:
            w = csv.writer(stream, lineterminator='\n')
            w.writerow(['platform','mode','case','format','rival','native_ns','rival_ns','speed_ratio'])
            w.writerows(results)
