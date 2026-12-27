#!/usr/bin/env python3
"""Exercise the file planner, its fallback and Linux file behavior."""

import argparse
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import build_window, encode_varint as var, TIMEOUT

HEADER = b"\xd6\xc3\xc4\0\0"
KEEP = b"keep me"
MIB = 1 << 20


def window(size, inst, addr=b"", data=b"", length=0, offset=0, prior=False):
    return build_window(win_ind=2 if prior else int(bool(length)), seg_len=length,
                        seg_pos=offset, target_len=size, data=data, inst=inst, addr=addr)


def add(n):
    return b"\1" + var(n)


def copy(n):
    return b"\x13" + var(n)


def repeated(seed, n):
    return (seed * ((n + len(seed) - 1) // len(seed)))[:n]


def sparse_histories():
    # Keep literal-heavy, source-heavy and shuffled windows large enough for
    # the sparse executor. The answer is assembled from the requested ranges.
    for trial in range(180):
        rng = random.Random(55013 + trial)
        source = rng.randbytes(384 * 1024 + 29)
        dictionary = source[17:-12]
        inst, addr, data, expected = (bytearray() for _ in range(4))

        def read(start, n):
            inst.extend(copy(n))
            addr.extend(var(start))
            expected.extend(dictionary[start:start+n])

        def emit(chunk):
            inst.extend(add(len(chunk)))
            data.extend(chunk)
            expected.extend(chunk)

        def back(start, n):
            inst.extend(copy(n))
            addr.extend(var(len(dictionary) + start))
            if n:
                seed = expected[start:start+n]
                expected.extend(repeated(seed, n))

        if trial % 3 == 0:
            emit(rng.randbytes(262144 + trial))
        elif trial % 3 == 1:
            read(0, 262144 + trial)
        else:
            for _ in range(520):
                read(rng.randrange(350000), 512)
        for j in range(30):
            n = rng.choice((0, 1, 7, 127, 128, 129, 255, 256, 257, 511, 512, 513))
            a = rng.randrange(len(dictionary) - 600)
            read(a, n)
            emit(rng.randbytes(rng.randrange(1, 19)))
            # Reuse a prior stripe, a literal, or the last expansion itself.
            if j % 3 == 0:
                start = rng.randrange(1, 1800) * 128 + rng.choice((-1, 0, 1))
            elif j % 3 == 1:
                start = len(expected) - rng.randrange(1, 162)
            else:
                start = rng.randrange(len(expected))
            back(start, n)
            back(len(expected) - rng.randrange(1, 75), rng.randrange(1, 92))
        body = window(len(expected), bytes(inst), bytes(addr), bytes(data), len(dictionary), 17)
        yield f"stripe-history-{trial}", source, body, expected


def cases():
    yield from sparse_histories()
    rng = random.Random(3284)
    for period in (1, 2, 3, 7, 31, 32, 63, 2047, 4095, 4096, 4097, 32768):
        seed = rng.randbytes(period)
        for n in (period - 1, period, 32769, MIB + 57):
            target = seed + repeated(seed, n)
            w = window(len(target), add(period) + copy(n), b"\0", seed)
            yield f"tile-{period}-{n}", b"", w, target
    for n in (0, 1, 4095, 32769, 2 * MIB + 7):
        yield f"fill-{n}", b"", window(n, b"\0" + var(n), data=b"q"), b"q" * n

    src = rng.randbytes(MIB + 932)
    # Check an empty COPY still primes NEAR, then reuse that cached address.
    yield "near-after-empty", src, window(8, copy(0) + b"\x33\x08", var(739) + b"\0",
                                        length=len(src)), src[739:747]
    yield "same-after-empty", src, window(8, copy(0) + b"\x93\x08", var(739) + b"\xe3",
                                        length=len(src)), src[739:747]
    w = window(MIB, copy(MIB), var(31), length=MIB + 31, offset=807)
    yield "direct", src, w, src[838:838 + MIB]
    yield "prior", src, w + window(100, copy(100), var(0), length=100, offset=43, prior=True), \
        src[838:838 + MIB] + src[881:981]
    # Alternating backward reads, short repeats and a RUN use independent buffers.
    offsets = list(range(0, 512 * 1024, 512))
    rng.shuffle(offsets)
    blocks = bytearray()
    addresses = bytearray()
    expected = bytearray()
    literals = bytearray()
    for i, a in enumerate(offsets):
        blocks += copy(512)
        addresses += var(a)
        expected += src[17 + a:17 + a + 512]
        if i % 92 == 0:
            blocks += b"\x04" + copy(48) + b"\0\x05"
            addresses += var(512 * 1024 + len(expected))
            expected += b"abc" * 17 + b"Y" * 5
            literals += b"abcY"
    tail = expected[-350:-150]
    yield "scatter-back", src, window(len(expected) + len(tail), bytes(blocks) + copy(len(tail)),
                                      bytes(addresses) + var(512 * 1024 + len(expected) - 350),
                                      bytes(literals), 512 * 1024, 17), expected + tail
    yield "scatter", src, window(len(expected), bytes(blocks), bytes(addresses), bytes(literals),
                                 512 * 1024, 17), expected

    # These windows keep only a small fraction of earlier output. Cross
    # stripe boundaries, nonzero offsets and the threshold for short reads.
    for i in range(36):
        n = (0, 1, 255, 256, 257, 511, 512, 513, 2047)[i % 9]
        first = 262144 + 17 * i
        more = rng.randbytes(first)
        off = 29
        dictionary = src[off:off + 600000]
        if i % 2 == 0:
            target = bytearray(dictionary[11:11 + first])
            inst, data, addr = copy(first), b"", var(11)
        else:
            target = bytearray(more)
            inst, data, addr = add(first), more, b""
        inst += copy(n) + add(3) + copy(769) + b"\0" + var(51)
        data += b"xyzQ"
        addr += var(121) + var(len(dictionary) + first + n)
        target += dictionary[121:121 + n] + b"xyz" + repeated(b"xyz", 769) + b"Q" * 51
        # Some ranges cover both direct input and earlier generated bytes.
        for pos, count in [(254, 522), (first - 11, 1330), (first + n + 768, 945),
                           (len(target) - 2, 1611), (first + n + 843, 417)]:
            addr += var(len(dictionary) + pos)
            inst += copy(count)
            target += repeated(target[pos:], count)
        w = window(len(target), inst, addr, data, len(dictionary), off)
        yield f"sparse-{i}", src, w + w, target * 2

    # Include both a dense set of paired operations and a late failure.
    data = rng.randbytes(20000)
    inst = bytes([163]) * len(data)
    addr = b"".join(var(i * 5) for i in range(len(data)))
    target = b"".join(bytes([b]) + src[i * 5:i * 5 + 4] for i, b in enumerate(data))
    yield "pairs", src, window(len(target), inst, addr, data, len(src)), target
    yield "pairs-truncated", src, window(len(target), inst, addr[:-1], data, len(src)), "TruncatedVarint"

    # Medium length mixed instructions take the in-memory route as well.
    count = 3072
    inst = (b"\x02" + copy(121)) * count
    data = rng.randbytes(count)
    offsets = [rng.randrange(len(src) - 121) for _ in range(count)]
    addr = b"".join(var(a) for a in offsets)
    expected = b"".join(bytes([b]) + src[a:a + 121] for b, a in zip(data, offsets))
    yield "medium-mixed", src, window(len(expected), inst, addr, data, len(src)), expected
    yield "medium-short", src, window(len(expected), inst, addr[:-1], data, len(src)), "TruncatedVarint"

    for n in (1, 13, 32767, 32768, 289331):
        first = src[7:106]
        mid = first + repeated(first[11:], 63536)
        after = mid + repeated(mid[-37:], n)
        inst = copy(len(first)) + copy(63536) + copy(n)
        addr = var(7) + var(117) + var(106 + len(mid) - 37)
        w = window(len(after), inst, addr, length=106)
        yield f"two-back-{n}", src, w + w, after + after

    literal = rng.randbytes(2 * MIB)
    yield "big-add", b"", window(len(literal), add(len(literal)), data=literal), literal
    for count in (2, 127, 4097, 131072, 131073):
        inst = bytes(rng.randint(2, 18) for _ in range(count))
        n = sum(inst) - count
        yield f"dense-{count}", b"", window(n, inst, data=literal[:n]), literal[:n]
    yield "many-windows", b"", window(1, b"\2", data=b"X") * 4097, b"X" * 4097
    yield "trailing-error", src, w + b"\x03", "InvalidWindowBounds"
    yield "short-data", b"", window(8, b"\x05\x05", data=b"no"), "Truncated"
    yield "too-much-data", b"", window(8, b"\x05\x04", data=b"12345678"), "SizeMismatch"
    yield "too-many-adds", b"", window(8, b"\x06\x05", data=b"12345678"), "SizeMismatch"
    yield "fallback-error", b"", window(0, add(0) * 65537 + copy(0), b"\0"), "InvalidAddress"
    yield "earlier-error", b"", window(1, copy(1), b"\0") + window(0, b"") * 4097, "InvalidAddress"

    # Generate the answer as we construct each instruction. No decoder under
    # test contributes to these expected bytes.
    for test in range(96):
        target, inst, data, addr = (bytearray() for _ in range(4))
        dictionary = src[:16384]
        for _ in range(rng.randrange(5, 100)):
            n = rng.randrange(0, 4000)
            mode = rng.randrange(4)
            if mode == 0:
                chunk = rng.randbytes(n)
                data += chunk
                inst += add(n)
            elif mode == 1:
                b = rng.randbytes(1)
                chunk = b * n
                inst += b"\0" + var(n)
                data += b
            elif mode == 2 or not target:
                a = rng.randrange(min(len(dictionary), len(dictionary) - n + 1))
                chunk = dictionary[a:a + n]
                inst += copy(n)
                addr += var(a)
            else:
                a = rng.randrange(len(target))
                chunk = repeated(target[a:], n)
                inst += copy(n)
                addr += var(len(dictionary) + a)
            target += chunk
        yield f"generated-{test}", dictionary, window(len(target), bytes(inst), bytes(addr),
                                                     bytes(data), len(dictionary)), target


def check(candidate, directory):
    src, patch, out = (directory / f for f in ("source", "patch", "output"))
    count = 0

    def run(name, source=src, dest=out, error=None, limit=None, stdin=None):
        nonlocal count
        command = [candidate, source, patch, dest]
        if limit is not None:
            command.append(str(limit))
        result = subprocess.run(command, input=stdin, capture_output=True, timeout=TIMEOUT)
        want = (1, f"ERR:{error}\n".encode()) if error else (0, b"")
        if (result.returncode, result.stderr) != want:
            sys.exit(f"{name}: expected {want}, got {result.returncode}, {result.stderr[:150]!r}")
        count += 1
        return result.stdout

    for name, source, body, expected in cases():
        src.write_bytes(source)
        patch.write_bytes(HEADER + body)
        out.write_bytes(KEEP)
        if isinstance(expected, str):
            run(name, error=expected)
            if out.read_bytes() != KEEP:
                sys.exit(f"{name}: decode error changed the destination")
        else:
            if expected:
                run(name, error="OutputTooSmall", limit=len(expected) - 1)
                if out.read_bytes() != KEEP:
                    sys.exit(f"{name}: short buffer changed the destination")
            run(name, limit=len(expected))
            if out.read_bytes() != expected:
                sys.exit(f"{name}: incorrect bytes")

    source = random.Random(99).randbytes(MIB)
    target = source[4096:]
    body = window(len(target), copy(len(target)), var(4096), length=len(source))
    for kind in ("same", "hard", "symlink"):
        src.write_bytes(source)
        out.unlink(missing_ok=True)
        if kind == "hard":
            os.link(src, out)
        elif kind == "symlink":
            out.symlink_to(src)
        dest = src if kind == "same" else out
        patch.write_bytes(HEADER + body + b"\x03")
        run(kind, dest=dest, error="InvalidWindowBounds")
        if src.read_bytes() != source:
            sys.exit(f"{kind}: source lost on invalid patch")
        patch.write_bytes(HEADER + body)
        run(kind, dest=dest)
        if dest.read_bytes() != target:
            sys.exit(f"{kind}: source truncated before decode")

    out.unlink(missing_ok=True)
    src.write_bytes(source)
    run("null", dest="/dev/null")
    run("pipe-in", source="/dev/stdin", stdin=source)
    if out.read_bytes() != target:
        sys.exit("wrong result from piped input")
    if run("pipe-out", dest="/dev/stdout") != target:
        sys.exit("wrong result on piped output")
    # Exercise the repeated vectored writes with pipe-sized back pressure.
    # A second open could send an early EOF.
    seed = source[:4097]
    more = 3 * MIB + 73
    tiled = seed + repeated(seed, more)
    patch.write_bytes(HEADER + window(len(tiled), add(len(seed)) + copy(more), b"\0", seed))
    fifo = directory / "fifo"
    os.mkfifo(fifo)
    with subprocess.Popen(["cat", fifo], stdout=subprocess.PIPE) as reader:
        try:
            with subprocess.Popen([candidate, src, patch, fifo]) as writer:
                try:
                    result, _ = reader.communicate(timeout=TIMEOUT)
                    if writer.wait(TIMEOUT) or reader.returncode or result != tiled:
                        sys.exit("named pipe closed early or received incorrect output")
                    count += 1
                finally:
                    if writer.poll() is None:
                        writer.kill()
        finally:
            if reader.poll() is None:
                reader.kill()

    patch.write_bytes(HEADER + body)
    # A destination on a different mount can reject copy_file_range.
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as second:
        dest = Path(second) / "out"
        run("portable-transfer", dest=dest)
        if dest.read_bytes() != target:
            sys.exit("wrong bytes after portable transfer")
    print(f"{count} file checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        check(args.candidate.resolve(), Path(folder))
