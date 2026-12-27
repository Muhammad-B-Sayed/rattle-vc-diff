#!/usr/bin/env python3
"""Check 64-bit file positions in a desktop build using a real 5 GiB file."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

GIB = 1 << 30
SIZE = 5 * GIB
FIRST = 4 * GIB - 23
POSITION = 4 * GIB - 37
READS = [(0, 4097), (255, 2051), (8193, 2045)]
SECOND = SIZE - FIRST - sum(n for _, n in READS)
A, B = b'2A-patch\0\xff', b'3B-\xffdelta\0!'
HEADER = bytes.fromhex('d6c3c40000')


def number(n):
    if not 0 <= n < 1 << 32:
        raise ValueError(n)
    digits = bytearray([n & 127])
    while n >= 128:
        n >>= 7
        digits.append(128 | (n & 127))
    return bytes(reversed(digits))


def window(n, data, codes, addresses, flag=0, start=0, length=0):
    body = number(n) + b'\0' + b''.join(number(len(s)) for s in (data, codes, addresses))
    body += data + codes + addresses
    prefix = bytes([flag]) + (number(length) + number(start) if flag else b'')
    return prefix + number(len(body)) + body


def tile(seed, n):
    return window(n, seed, b'\x01' + number(len(seed)) + b'\x13' + number(n - len(seed)), b'\0')


def read_window(flag, start, length, reads):
    return window(sum(n for _, n in reads), b'', b''.join(b'\x13' + number(n) for _, n in reads),
                  b''.join(number(offset) for offset, _ in reads), flag, start, length)


def expected():
    # Generate expected bytes directly by index without decoding either patch.
    def at(pos):
        return A[pos % len(A)] if pos < FIRST else B[(pos - FIRST) % len(B)]

    tail = bytes(at(POSITION + offset + i) for offset, size in READS for i in range(size))
    digest = hashlib.sha256()
    for seed, left in ((A, FIRST), (B, SECOND)):
        chunk = seed * ((1 << 20) // len(seed))
        while left:
            n = min(left, len(chunk))
            digest.update(chunk[:n])
            left -= n
    digest.update(tail)
    return digest.hexdigest(), tail + tail[-13:]


def patches():
    body = tile(A, FIRST) + tile(B, SECOND) + read_window(2, POSITION, 16384, READS)
    # The final source COPY ends exactly at EOF. Its offset within the
    # segment fits in u32, while its absolute position does not.
    end = (1 << 32) - 1
    last = read_window(1, end, SIZE - end, [(SIZE - end - 13, 13)])
    return HEADER + body, HEADER + read_window(1, POSITION, 16384, READS) + last


def hashed(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def check(exe, work):
    if shutil.disk_usage(work).free < SIZE + 2 * GIB:
        raise SystemExit('Choose a working directory with at least 7 GiB free')
    src, delta, out = (work / name for name in ('old file', 'update.vcdiff', 'new file'))
    dest = work / 'selection'
    large, select = patches()
    digest, sample = expected()
    src.write_bytes(b'')
    delta.write_bytes(large)
    out.write_bytes(b'keep')
    short = subprocess.run([exe, src, delta, out, str(SIZE - 1)], capture_output=True, timeout=30)
    if (short.returncode, short.stdout, short.stderr, out.stat().st_size) != (1, b'', b'ERR:OutputTooSmall\n', 4):
        raise SystemExit(f'Unexpected result at short limit: {short!r}')
    if out.read_bytes() != b'keep':
        raise SystemExit('Changed the previous file on rejection')
    success = subprocess.run([exe, src, delta, out, str(SIZE)], check=True,
                             capture_output=True, timeout=600)
    if success.stdout or success.stderr:
        raise SystemExit(f'Unexpected message from 5 GiB decode: {success!r}')
    if out.stat().st_size != SIZE or hashed(out) != digest:
        raise SystemExit('5 GiB output mismatch')
    delta.write_bytes(select)
    success = subprocess.run([exe, out, delta, dest, str(len(sample))], check=True,
                             capture_output=True, timeout=60)
    if success.stdout or success.stderr:
        raise SystemExit(f'Unexpected message from source reads: {success!r}')
    if dest.stat().st_size != len(sample) or dest.read_bytes() != sample:
        raise SystemExit('Source read mismatch near 4 GiB or EOF')
    print(f'Passed 5 GiB output, one-byte-short rejection and {len(sample)}-byte selection. SHA-256 {digest}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('program', type=Path)
    parser.add_argument('--work-dir', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=args.work_dir) as tmp:
        check(args.program.resolve(), Path(tmp))
