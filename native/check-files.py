#!/usr/bin/env python3
"""Check the Rust CLI on the Linux dense fixtures without assuming any worker threads."""
import argparse
from pathlib import Path
import resource
import runpy
import shutil
import signal
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = runpy.run_path(str(ROOT / 'scripts/check-dense-windows.py'))
KEEP = b'preserve this file'


def partial_write():
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    cap = FIXTURES['SHORT']
    resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))


def check(directory, exe):
    src, twin, want, out, patch = [directory / name for name in ('src', 'twin', 'want', 'out', 'patch')]
    windows = FIXTURES['fixture'](src, twin, want)
    patch.write_bytes(FIXTURES['HEADER'] + b''.join(windows))
    count = 0
    for fixture in ('mixed', 'literals'):
        if fixture == 'literals':
            FIXTURES['heavy_fixture'](src, patch, want)
        size = want.stat().st_size

        def run(dest=out, limit=size, *, source=src, error=None, fail_write=False):
            nonlocal count
            cmd = [exe, source, patch, dest, str(limit)]
            result = subprocess.run(cmd, capture_output=True, timeout=60,
                                    preexec_fn=partial_write if fail_write else None)
            assert not result.stdout, cmd
            if fail_write or dest == Path('/dev/full'):
                assert result.returncode == 3 and result.stderr.startswith(b'File error: '), result
                if fail_write:
                    assert dest.stat().st_size == FIXTURES['SHORT']
                    subprocess.run(['cmp', '-n', str(FIXTURES['SHORT']), dest, want], check=True)
            elif error:
                assert (result.returncode, result.stderr) == (1, f'ERR:{error}\n'.encode()), result
                assert dest.stat().st_size == len(KEEP) and dest.read_bytes() == KEEP, cmd
            else:
                assert result.returncode == 0 and not result.stderr, result
                subprocess.run(['cmp', '--', dest, want], check=True)
            count += 1

        out.unlink(missing_ok=True)
        run()
        run()
        run(fail_write=True)
        if Path('/dev/full').exists():
            run(Path('/dev/full'))
        out.write_bytes(KEEP)
        run(limit=size-1, error='OutputTooSmall')
        length = patch.stat().st_size
        with patch.open('ab') as stream:
            stream.write(b'\x03')
        run(error='InvalidWindowBounds')
        with patch.open('r+b') as stream:
            stream.truncate(length)
        # Keep src intact for the next check. Either alias replaces the input.
        if fixture == 'mixed':
            run(twin, source=twin)
        else:
            shutil.copyfile(src, twin)
            out.unlink()
            out.hardlink_to(twin)
            run(source=twin)
        run(patch)
        assert not list(directory.glob('.rattle-vcdiff-*.tmp'))
        print(f'{fixture}: checked {size:,} bytes')
    print(f'Passed {count} dense file checks')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, default=ROOT / 'native/target/release/rattle-vcdiff-native')
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp), parser.parse_args().candidate.resolve())
