#!/usr/bin/env python3
"""Build reference adapters and regenerate the 20 public benchmark inputs on this OS."""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT/'benchmarks'))
from matrix.common import digest, inventory, require
from matrix.prepare import checked_patch, validate
import race
import compare

EXE = '.exe' if os.name == 'nt' else ''


def run(*argv):
    subprocess.run(argv, check=True, stdin=subprocess.DEVNULL, timeout=600)


def download(path, sha, urls):
    if not path.exists():
        for url in urls:
            tmp = path.with_suffix('.partial')
            result = subprocess.run(['curl', '-q', '-fLsS', '--retry', '2', '--max-time', '45',
                                     '--proto', '=https', '--max-filesize', '30000000',
                                     '-o', tmp, url], timeout=160)
            if not result.returncode and digest(tmp) == sha:
                tmp.replace(path)
                break
            tmp.unlink(missing_ok=True)
    require(path.is_file() and digest(path) == sha, f'unavailable or changed: {path}')


def urls(name):
    if name.endswith('.zip'):
        return [f'https://www.sqlite.org/2025/sqlite-amalgamation-{name}']
    if name.startswith('curl-'):
        return [f'https://curl.se/download/{name}']
    if name.startswith('jq-'):
        return [f'https://github.com/jqlang/jq/releases/download/{name}/jq-linux-amd64']
    return [f'https://{server}/gnu/make/{name}'
            for server in ['ftp.gnu.org', 'mirrors.kernel.org', 'ftpmirror.gnu.org']]


def references(work, cache):
    pins = runpy.run_path(str(ROOT/'scripts/check-upstream/check.py'))['PINS']
    for commit, (repo, sha) in pins.items():
        archive = cache / (commit + '.tar.gz')
        download(archive, sha, [f'https://codeload.github.com/{repo}/tar.gz/{commit}'])
        with tarfile.open(archive) as tar:
            tar.extractall(work, filter='data')
    run('cmake', '-S', HERE, '-B', work, '-DSOURCES=' + work.as_posix(),
        '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_POLICY_VERSION_MINIMUM=3.5')
    run('cmake', '--build', work, '--config', 'Release', '--target', 'memory-c',
        '--parallel', '2')
    # The locked library runner expects the pinned Lotlab checkout as its sibling.
    shutil.copytree(ROOT/'benchmarks/library/rust', work/'rust',
                    ignore=shutil.ignore_patterns('target'), dirs_exist_ok=True)
    run('cargo', 'build', '--manifest-path', work/'rust/Cargo.toml', '--release', '--locked', '-j2')
    exe = 'memory-rust' + EXE
    shutil.copy2(work/'rust/target/release'/exe, work/'bin'/exe)
    run('cargo', 'build', '--manifest-path', work/'lotlab/Cargo.toml', '--release', '--locked',
        '--bin', 'xdelta', '--target-dir', work/'rust/target', '-j2')
    shutil.copy2(work/'rust/target/release'/('xdelta'+EXE), work/'bin'/('xdelta'+EXE))


def fixtures(work, cache):
    compare.XDELTA = work/'bin'/('xdelta3' + EXE)
    os.environ.pop('XDELTA', None)
    for name, sha in race.ARCHIVES.items():
        download(cache/name, sha, urls(name))
    for key, expected in inventory().items():
        suite, name = key.split('/')
        if suite != 'inputs':
            continue
        folder = work/key
        folder.mkdir(parents=True, exist_ok=True)
        patch = folder/'patch'
        patch.unlink(missing_ok=True)
        (folder/'target').write_bytes(race.fixture(name, folder/'source', patch, cache))
        (folder/'edited').unlink(missing_ok=True)
        validate(folder, expected)
        with (folder/'checked').open('wb') as out:
            checked_patch(folder, out.write)
        (folder/'xdelta').unlink(missing_ok=True)
        subprocess.run([compare.XDELTA, '-e', '-D', '-S', 'none', '-s', 'source', 'target',
                        'xdelta'], cwd=folder, check=True, timeout=180)
        print('Verified', name, flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('work', type=Path)
    p.add_argument('--cache', type=Path)
    args = p.parse_args()
    work = args.work.resolve()
    cache = args.cache or work/'downloads'
    cache.mkdir(exist_ok=True, parents=True)
    references(work, cache)
    fixtures(work, cache)
