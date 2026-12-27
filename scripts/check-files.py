#!/usr/bin/env python3
"""Exercise file, resource and concurrency boundaries of the Linux CLI."""
import argparse
import os
from pathlib import Path
import random
import resource
import signal
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from oracle.run_diff import build_window, encode_varint as var

MIB = 1 << 20
HEADER = b"\xd6\xc3\xc4\0\0"
KEEP = b"preserve existing contents"


def window(size, data, codes, addresses=b"", source=0, position=0, flag=0):
    return build_window(win_ind=flag, seg_len=source, seg_pos=position,
                        target_len=size, data=data, inst=codes, addr=addresses)


def expansion(n):
    # A reference to the previous target forces in-memory decoding. The final
    # RUN lets us check output growth without allocating n bytes in the oracle.
    return (HEADER + window(3, b"abc", b"\x04") +
            window(n - 3, b"z", b"\x13\x03\0" + var(n - 6), b"\0", 3, 0, 2))


def edited_windows(src, expected):
    """Build the target independently, including edits inside longer source runs."""
    rng = random.Random(84605)
    offset = 137
    source = rng.randbytes(5 * MIB)
    with src.open("wb") as f:
        f.seek(offset)
        f.write(source)
        tail = 192 * MIB - len(source)
        f.seek(tail)
        f.write(source)
    patch = bytearray(HEADER)
    instructions = 0
    with expected.open("wb") as f:
        for i in range(17):
            # Unequal sizes and an empty window exercise both worker splits.
            if i == 7:
                patch += window(0, b"", b"")
            size = 4 * MIB + 97 * i
            block = bytearray(source[:size])
            data, codes, addresses = bytearray(), bytearray(), bytearray()
            for pos in range(0, size - 6144, 6144):
                literal = rng.randbytes(3)
                other = rng.randrange(len(source) - 13)
                marker = bytes([i])
                data += literal + marker
                # COPY a prefix, ADD and repeat a literal, then copy from a
                # different source location and repeat that overlapping seed.
                codes += b"\x13" + var(3072) + b"\x04\x13\x0b\x13\x0d\x13\x14\x00\x05"
                addresses += var(pos) + var(len(source) + pos + 3072)
                addresses += var(other) + var(len(source) + pos + 3086)
                replacement = (literal * 5)[:14] + (source[other:other + 13] * 3)[:33] + marker * 5
                start = pos + 3072
                block[start:start + len(replacement)] = replacement
                resume = start + len(replacement)
                codes += b"\x13" + var(pos + 6144 - resume)
                addresses += var(resume)
            end = pos + 6144
            codes += b"\x13" + var(size - end)
            addresses += var(end)
            instructions += len(codes)
            patch += window(size, bytes(data), bytes(codes), bytes(addresses), len(source), offset, 1)
            f.write(block)
        # Read across the end of the first prefetched span. Insert and
        # delete bytes to change alignment, then start a new read at EOF.
        extra = b"insert"
        spans = [(0, 8192), (8192, 150000), (158192, 8192),
                 (166384 + len(extra), 2 * MIB), (len(source) - 701, 701)]
        codes, addresses = bytearray(), bytearray()
        size = len(extra)
        for index, (start, length) in enumerate(spans):
            if index == 2:
                codes.append(len(extra) + 1)
                f.write(extra)
            codes += b"\x13" + var(length)
            addresses += var(start)
            f.write(source[start:start + length])
            size += length
        # Leave target room after the last source byte. Read-ahead must
        # stop at the source boundary even though there is space to spare.
        codes += b"\x00" + var(8192)
        f.write(b"z" * 8192)
        instructions += len(codes)
        patch += window(size + 8192, extra + b"z", bytes(codes), bytes(addresses), len(source), tail, 1)
    assert 131072 < instructions <= src.stat().st_size // 1024
    assert len(patch) <= src.stat().st_size // 64
    return bytes(patch)


def exercise(exe, path):
    src, patch, out = (path / name for name in ("source", "patch", "out"))
    count = 0
    source = random.Random(1904).randbytes(3 * MIB + 127)
    src.write_bytes(source)

    def check(name, code=0, error=None, limit=None, *, dest=out, affinity=None, refuse=False,
              cap_memory=False, short_write=False):
        nonlocal count
        args = [exe, src, patch, dest]
        if limit is not None:
            args.append(str(limit))
        if dest == out:
            out.write_bytes(KEEP)

        def restrict():
            # These limits apply only to this subprocess, never the machine.
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            if refuse:
                resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
            if short_write:
                signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
                resource.setrlimit(resource.RLIMIT_FSIZE, (MIB + 23, MIB + 23))
            if cap_memory:
                _, hard = resource.getrlimit(resource.RLIMIT_AS)
                cap = 1024 * MIB
                resource.setrlimit(resource.RLIMIT_AS,
                                   (cap if hard == resource.RLIM_INFINITY else min(cap, hard), hard))
            if affinity:
                os.sched_setaffinity(0, affinity)

        p = subprocess.run(args, capture_output=True, timeout=12, preexec_fn=restrict)
        if p.returncode != code or p.stdout:
            sys.exit(f"{name}: exit {p.returncode}, stderr {p.stderr[:160]!r}")
        if error and p.stderr != f"ERR:{error}\n".encode():
            sys.exit(f"{name}: got {p.stderr!r}, expected {error}")
        if code in (1, 2) and dest == out and out.read_bytes() != KEEP:
            sys.exit(f"{name}: early failure changed output")
        count += 1

    def verify(n):
        if out.stat().st_size != n:
            sys.exit(f"bad output size {n}")
        with out.open("rb") as f:
            if f.read(6) != b"abcabc":
                sys.exit("bad initial reference to earlier window")
            while chunk := f.read(65536):
                if chunk != b"z" * len(chunk):
                    sys.exit(f"bad RUN in {n}-byte output")

    cpus = sorted(os.sched_getaffinity(0))
    setups = [{"affinity": cpus[:1]}, {"refuse": True}, {}]
    if len(cpus) >= 2:
        setups.append({"affinity": cpus[:2]})
    if len(cpus) >= 4:
        setups.append({"affinity": cpus[:4]})

    for n in [2 * MIB - 1, 2 * MIB, 2 * MIB + 1, 32 * MIB, 32 * MIB + 1,
              64 * MIB, 64 * MIB + 1, 129 * MIB + 123]:
        patch.write_bytes(expansion(n))
        check(f"expanded {n}", limit=n)
        verify(n)
        check(f"short {n}", 1, "OutputTooSmall", n - 1)
        if n > 64 * MIB:
            check("default limit", 1, "OutputTooSmall")
        if n == 2 * MIB + 1:
            for setup in setups:
                check(f"worker {setup}", **setup)
                verify(n)
            patch.write_bytes(expansion(n) + window(5, b"", b"\x13\x05", b"\x00"))
            check("failure after preparation", 1, "InvalidAddress")

    # The invalid first instruction wins even when a later window claims
    # nearly 2 GiB. The small source rules out a speculative large allocation.
    bad = window(1, b"", b"\x13\x01", b"\0", 0, 0, 2)
    claim = 2048 * MIB
    patch.write_bytes(HEADER + bad + window(claim - 1, b"z", b"\0" + var(claim - 1)))
    check("early error with a large hint", 1, "InvalidAddress", claim, cap_memory=True)

    # A regular source near half of an explicitly sized large target.
    # Exact and higher limits both allow the full declared size.
    n = 129 * MIB + 123
    patch.write_bytes(expansion(n))
    with src.open("wb") as f:
        f.truncate(65 * MIB)
    for setup in ({"affinity": cpus[:1]}, {"refuse": True}, {}):
        check("large exact", limit=n, **setup)
        verify(n)
    check("large excess", limit=n + 1)
    verify(n)
    check("large generic ceiling", limit=2048 * MIB)
    verify(n)
    check("large short", 1, "OutputTooSmall", n - 1)
    patch.write_bytes(expansion(n) + window(1, b"", b"\x13\x01", b"\0"))
    check("large late rejection", 1, "InvalidAddress", 2048 * MIB)
    src.write_bytes(source)

    # A large, non-aligned patch exercises a grown patch buffer and a cached
    # source at a nonzero offset. The final copy crosses a stripe boundary.
    rng = random.Random(3094)
    literal = rng.randbytes(2 * MIB + 357)
    # The first case selects ordinary decoding. Keep the second below
    # 4096 instruction bytes so it also tests sparse file execution.
    for copies in (1801, 1250):
        data = bytearray(literal)
        codes = bytearray(b"\1" + var(len(literal)))
        addresses = bytearray()
        size = len(source) - 37
        for _ in range(copies):
            a = rng.randrange(size - 385)
            codes += b"\x13" + var(385)
            addresses += var(a)
            data += source[37 + a:37 + a + 385]
        codes += b"\x13" + var(400)
        addresses += var(size + len(data) - 251)
        seed = data[-251:]
        data += seed + seed[:149]
        patch.write_bytes(HEADER + window(len(data), literal, bytes(codes), bytes(addresses), size, 37, 1))
        for setup in setups:
            check(f"offset {copies} {setup}", **setup)
            if out.read_bytes() != data:
                sys.exit(f"split read differed for {copies} {setup}")
    # The input and output can name the same file even though their paths
    # differ. Recover all bytes through the in-memory route before truncating.
    alias = path / "alias"
    alias.hardlink_to(src)
    check("parallel hardlink", dest=alias)
    if src.read_bytes() != data:
        sys.exit("wrong bytes on large in-place update")
    alias.unlink()
    src.write_bytes(source)
    backup = patch.read_bytes()
    check("patch as output", dest=patch)
    if patch.read_bytes() != data:
        sys.exit("patch was overwritten too soon")
    patch.write_bytes(backup)
    check("destination is directory", 3, dest=path)
    if Path("/dev/full").exists():
        check("destination full", 3, dest=Path("/dev/full"))
        patch.write_bytes(expansion(3 * MIB))
        check("full after memory fallback", 3, dest=Path("/dev/full"))
    for limit in ("-1", "x", "", 2 ** 64):
        check("bad capacity", 2, limit=limit)
    expected = path / "expected"
    body = edited_windows(src, expected)
    size = expected.stat().st_size
    patch.write_bytes(body)
    for setup in setups:
        check(f"independent windows {setup}", limit=2 ** 31, **setup)
        subprocess.run(["cmp", "--", expected, out], check=True, timeout=10)
    check("partial write across workers", 3, limit=size, short_write=True)
    if out.stat().st_size > MIB + 23:
        sys.exit("worker wrote beyond the file size limit")
    check("independent windows short", 1, "OutputTooSmall", size - 1)
    patch.write_bytes(body + window(1, b"", b"\x13\x01", b"\0"))
    check("independent windows late error", 1, "InvalidAddress", size + 1)
    patch.write_bytes(body)
    alias.hardlink_to(src)
    check("large linked output", limit=size, dest=alias)
    subprocess.run(["cmp", "--", expected, src], check=True, timeout=10)
    alias.unlink()
    src.write_bytes(source)
    patch.write_bytes(HEADER + window(0, b"", b""))
    check("maximum limit", limit=2 ** 64 - 1)
    if out.stat().st_size:
        sys.exit("successful empty window left stale bytes")
    patch.unlink()
    check("missing patch", 3)
    if out.read_bytes() != KEEP:
        sys.exit("missing input changed destination")
    print(f"Passed {count} file boundary checks on {len(cpus)} available CPUs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        exercise(args.candidate.resolve(), Path(directory))
