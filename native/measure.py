#!/usr/bin/env python3
"""Recheck v2 library and file decoders on identical, hash-pinned inputs."""
import argparse
import csv
import json
import os
from pathlib import Path
import platform
import shutil
import statistics as stats
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'benchmarks'))
from matrix.common import digest, inventory, order, require
from matrix.prepare import integer


def damage(patch, path):
    """Flip only a bit in the first checksum. The output data hasn't changed."""
    shutil.copyfile(patch, path)
    with path.open("r+b") as f:
        if f.read(5)[4] == 4:
            f.seek(integer(f), 1)
        flag = f.read(1)[0]
        require(flag & 4, "missing checksum")
        if flag & 3:
            integer(f)
            integer(f)
        integer(f)
        integer(f)
        require(f.read(1) == b"\0", "compressed delta")
        for _ in range(3):
            integer(f)
        bit = f.read(1)[0] ^ 1
        f.seek(-1, 1)
        f.write(bytes([bit]))


def check_rejection(cmd, folder, damaged, out):
    out.unlink(missing_ok=True)
    proc = subprocess.run([*cmd, folder/'source', damaged, folder/'target', out, '1'],
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=180)
    require(proc.returncode in (0, 1), f'checksum probe failed: {cmd} {proc.stderr[:100]}')
    if proc.returncode == 1:
        require(not out.exists(), 'rejected patch wrote output')
        return True
    require(len(cmd) > 1, f'{cmd} accepted a wrong checksum')
    return False


def commands(args):
    suffix = '.exe' if os.name == 'nt' else ''
    native = args.native / ('examples/memory' if args.mode == 'memory' else 'rattle-vcdiff-native')
    tools = {'native': [Path(str(native) + suffix)]}
    if args.rattle:
        tools['rattle'] = [args.rattle]
    if args.rivals:
        if args.mode == 'process':
            tools['xdelta3'] = [args.rivals/('xdelta3'+suffix), '-d', '-q', '-D', '-R', '-s']
            tools['lotlab'] = [args.rivals/('xdelta'+suffix), 'apply', '-s']
            return tools
        if args.mode != 'memory':
            raise ValueError('library adapters require --mode memory')
        for lang, names in [('c', ['xdelta3', 'open-vcdiff']), ('rust', ['lotlab', 'oxidelta'])]:
            for name in names:
                tools[name] = [args.rivals / ('memory-' + lang + suffix), name]
    return tools


def process(cmd, folder, patch, output):
    args = [*cmd, folder/'source', patch]
    if 'apply' in cmd:
        args.append('-o')
    args.append(output)
    if len(cmd) == 1 and (folder/'target').stat().st_size > (64 << 20):
        args.append('2147483648')
    start = time.perf_counter_ns()
    result = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, timeout=180)
    return result, time.perf_counter_ns() - start


def trial(args, cmd, folder, patch, output, expected):
    output.unlink(missing_ok=True)
    if args.mode == 'process':
        proc, elapsed = process(cmd, folder, patch, output)
        require(proc.returncode == 0, f'{cmd} failed on {patch}: {proc.returncode} {proc.stderr[:240]}')
        require(digest(output) == expected, f'wrong bytes {cmd} {patch}')
        return [elapsed]
    if args.mode == 'memory':
        call = [*cmd, folder / 'source', patch, folder / 'target', output, str(args.iterations + 1)]
    else:
        call = [args.timer, '--matrix', args.pages, 'time', '-', *cmd, folder / 'source',
                patch, output]
        if (folder/'target').stat().st_size > (64 << 20):
            call.append('2147483648')
    proc = subprocess.run(call, capture_output=True, stdin=subprocess.DEVNULL, timeout=180)
    if args.mode == 'memory' and proc.returncode == 1 and len(cmd) > 1:
        require(not output.exists(), 'rejection with output')
        return []
    require(proc.returncode == 0, f'{cmd} failed on {patch}: {proc.returncode} {proc.stderr[:240]}')
    require(digest(output) == expected, f'wrong bytes {cmd} {patch}')
    if args.mode == 'memory':
        ns = [int(x) for x in proc.stdout.splitlines()]
        require(len(ns) == args.iterations + 1 and min(ns) > 0, 'invalid timings')
        return ns[1:]  # drop the first decode of each process
    fields = proc.stdout.split()
    require(len(fields) == 11 and int(fields[6]) == (args.pages == 'off'), 'timer policy')
    return [round(float(fields[0]) * 1e6)]


def main(args):
    os.environ.pop('XDELTA', None)
    tools = commands(args)
    cases = inventory()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    hashes = {key: digest(value[0]) for key, value in tools.items()}
    meta = dict(host=platform.system(), arch=platform.machine(), kernel=platform.release(),
                affinity=sorted(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else None,
                mode=args.mode, pages=args.pages if args.mode == 'file' else None,
                rounds=args.rounds, binaries=hashes, cases=args.cases or [
                    k for k in cases if k.startswith('inputs/')], formats=args.formats,
                iterations=args.iterations if args.mode == 'memory' else 1)
    args.report.with_suffix('.json').write_text(json.dumps(meta, indent=2) + '\n')
    ratios = {}
    with tempfile.TemporaryDirectory(dir=args.scratch) as temp, args.report.open('w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['case','format','decoder','round','ns','target_sha256','patch_sha256'])
        for case in args.cases or [n for n in cases if n.startswith('inputs/')]:
            folder = args.inputs / case
            for k in ('source','patch','target'):
                require(digest(folder / k) == cases[case][k + '_sha256'], f'{case}: changed {k}')
            expected = cases[case]['target_sha256']
            for fmt in args.formats:
                patch = folder / ('patch' if fmt == 'plain' else fmt)
                sha = digest(patch)
                timings = {key: [] for key in tools}
                active = dict(tools)
                if args.mode == 'memory' and fmt != 'plain':
                    damaged = Path(temp)/'damaged'
                    damage(patch, damaged)
                    for key, cmd in tools.items():
                        if not check_rejection(cmd, folder, damaged, Path(temp)/'out'):
                            w.writerow([case, fmt, key, -1, 'ignored_checksum', '', sha])
                            del active[key]
                if args.mode == 'process' and fmt != 'plain':
                    damaged = Path(temp)/'damaged'
                    damage(patch, damaged)
                    out = Path(temp)/'control'
                    for key, cmd in tools.items():
                        out.unlink(missing_ok=True)
                        proc, _ = process(cmd, folder, damaged, out)
                        require(0 < proc.returncode < 128, f'{key}: bad checksum not rejected normally')
                        if key == 'native':
                            require(proc.stderr == b'ERR:ChecksumMismatch\n' and not out.exists(),
                                    'incorrect checksum diagnostic or leaked output')
                # File trials warm the same paths once. Each timed call uses a fresh output.
                for r in range(-int(args.mode != 'memory'), args.rounds):
                    for key in order((case, fmt), r, active):
                        vals = trial(args, tools[key], folder, patch, Path(temp) / 'out', expected)
                        if r >= 0:
                            for n in vals or ['reject']:
                                w.writerow([case, fmt, key, r, n, expected if vals else '', sha])
                            timings[key].extend(vals)
                f.flush()
                for key, values in timings.items():
                    count = args.rounds * (args.iterations if args.mode == 'memory' else 1)
                    require(len(values) == count or (not values and len(tools[key]) > 1),
                            f'inconsistent acceptance: {key} {case} {fmt}')
                med = {k: stats.median(v) for k, v in timings.items() if v}
                require('native' in med, 'missing native')
                for key in med:
                    if key != 'native':
                        ratios.setdefault((fmt, key), []).append(med[key]/med['native'])
                print(case, fmt, 'us', {k:round(v / 1000, 1) for k,v in med.items()}, flush=True)
        for (fmt, key), xs in ratios.items():
            print(fmt, key, len(xs), 'native speed ratio', round(stats.geometric_mean(xs),4),
                  'wins', sum(x>1 for x in xs), 'min', round(min(xs), 3), flush=True)
    require(hashes == {k: digest(v[0]) for k,v in tools.items()}, 'binary changed during measurement')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode', choices=['memory','file','process'], default='memory')
    p.add_argument('--inputs', type=Path, default=ROOT/'build/v02')
    p.add_argument('--native', type=Path, default=HERE/'target/release')
    p.add_argument('--timer', type=Path, default=ROOT/'build/v02/time-one')
    p.add_argument('--pages', choices=['off','allowed'], default='off')
    p.add_argument('--rattle', type=Path)
    p.add_argument('--rivals', type=Path)
    p.add_argument('--report', type=Path, required=True)
    p.add_argument('--scratch', type=Path)
    p.add_argument('--cases', nargs='+', choices=inventory())
    p.add_argument('--formats', nargs='+', choices=['plain','checked','xdelta'], default=['plain','checked'])
    p.add_argument('--rounds', type=int, default=4)
    p.add_argument('--iterations', type=int, default=7)
    args = p.parse_args()
    if min(args.rounds, args.iterations) <= 0:
        p.error('positive sample counts required')
    main(args)
