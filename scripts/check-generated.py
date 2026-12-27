#!/usr/bin/env python3
"""Check generated v0 patches against the strict Python decoder and a file CLI."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import random
import resource
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from oracle.run_diff import TIMEOUT, VcdiffError, build_window, decode_vcdiff, encode_varint as var

HEADER = b"\xd6\xc3\xc4\0\0"
KEEP = b"\xffexisting destination\0" * 3
SOURCE, TARGET = 1, 2
SMALL = "OutputTooSmall"


@dataclass(frozen=True)
class Case:
    name: str
    source: bytes
    patch: bytes
    expected: bytes | str
    # The Python reference has no capacity argument. Specify competing errors
    # by hand at the boundary where the next window starts to fit.
    limits: tuple[tuple[int, str], ...] = ()


def window(n, inst=b"", data=b"", addr=b"", segment=(0, 0, 0)):
    flag, length, offset = segment
    return build_window(win_ind=flag, seg_len=length, seg_pos=offset,
                        target_len=n, data=data, inst=inst, addr=addr)


def literal(data):
    return window(len(data), b"\x01" + var(len(data)), data)


def cache_window(rng, flag, offset, dictionary, low, base):
    """Compute bytes from known spans without resolving addresses or using a code table."""
    seed = rng.randbytes(2304)
    inst = bytearray(b"\x01" + var(len(seed)))
    data = bytearray(seed)
    addr = bytearray()
    out = bytearray(seed)

    # Check that the previous window left neither SAME entries nor a NEAR base.
    # Three SAME lookups followed by NEAR[3] bring the cursor back to slot zero.
    inst.extend((116, 132, 148, 100))
    addr.extend((low, low, low, 0))
    out += dictionary[:4] * 4

    # Two full rotations of zero-length copies. Each new address replaces a
    # colliding SAME entry. The winning set can be in the dictionary or target.
    slots = (low, 256 + low, 512 + low, 31)
    for start in (base + 768, base):
        for slot in slots:
            inst += b"\x13\0"
            addr += var(start + slot)

    history = dictionary + seed
    for i, delta in enumerate((0, 1, 127, 128)):
        # ADD 1 + COPY 4 NEAR[i]. Each COPY overwrites the slot just used.
        byte = rng.randbytes(1)
        inst.append(163 + 12 * (2 + i))
        data += byte
        addr += var(delta)
        pos = base + slots[i] + delta
        out += byte + history[pos:pos + 4]
    for bank in range(3):
        # COPY 4 SAME + ADD 1. The high bit of the raw index must survive.
        byte = rng.randbytes(1)
        inst.append(247 + 6 + bank)
        addr.append(low)
        data += byte
        pos = base + slots[bank]
        out += history[pos:pos + 4] + byte

    # Both paired copies start in the literal just added and overlap it.
    tail = rng.randbytes(4)
    inst.extend((183, 163))  # ADD 3 + HERE 6, ADD 1 + SELF 4
    data += tail
    addr += var(3)
    out += tail[:3] * 3
    addr += var(len(dictionary) + len(out))
    out += tail[3:] * 5
    return window(len(out), inst, data, addr, (flag, len(dictionary), offset)), bytes(out)


def histories():
    for low in (128, 193, 255):
        for base in (0, 768, 2304, 3072):
            name = f"cache/index={low}/base={base}"
            rng = random.Random(3284 + low + base)
            source = rng.randbytes(3000)
            patch, target = HEADER, b""
            for offset in (127, 128):
                w, chunk = cache_window(rng, SOURCE, offset, source[offset:offset + 2304],
                                        low, base)
                patch += w
                target += chunk
            yield Case(name, source, patch, target)

            # Span both earlier windows, then reference the first window again
            # after the history has grown past the CLI's initial allocation.
            seam = len(target) // 2 - 513
            w, chunk = cache_window(rng, TARGET, seam, target[seam:seam + 2304], low, base)
            patch += w + window(65537, b"\0" + var(65537), b"Q")
            target += chunk + b"Q" * 65537
            patch += window(2304, b"\x13" + var(2304), addr=b"\0", segment=(TARGET, 2304, 17))
            yield Case(name + "/prior", source, patch, target + target[17:2321])


def copy_boundaries():
    """Move a COPY by one byte across the dictionary boundary in every mode."""
    rng = random.Random(9001)
    source, prior = rng.randbytes(2048), rng.randbytes(2048)
    prefix = HEADER + literal(prior)
    for flag in (SOURCE, TARGET):
        dictionary = source if flag == SOURCE else prior
        for mode in range(9):
            # Both offsets end in a raw SAME index of 254 or 255.
            length = 768 + 256 * (mode % 3) + 255 + 3
            segment = (flag, length, 13)
            name = f"segment={flag}/mode={mode}"
            for remaining in (4, 3):
                pos = length - remaining
                inst = bytes([20 + 16 * mode])  # fixed COPY 4
                if mode >= 6:
                    inst = b"\x13\0" + inst
                    addr = var(pos) + bytes([pos % 256])
                else:
                    addr = var(remaining if mode == 1 else pos)  # NEAR bases start at zero
                if remaining == 4:
                    body = window(4, inst, addr=addr, segment=segment)
                    chunk = dictionary[13 + pos:13 + pos + 4]
                    yield Case(name + "/edge", source, prefix + body, prior + chunk)
                    continue
                end = len(prior) + 4
                for suffix, encoded, error in (
                    ("cross", addr, "CrossSegmentCopy"),
                    ("missing", addr[:-1], "Truncated" if mode >= 6 else "TruncatedVarint"),
                ):
                    # A later unsupported flag must never mask the current error.
                    body = window(4, inst, addr=encoded, segment=segment)
                    yield Case(f"{name}/{suffix}", source, prefix + body + b"\x07", error,
                               ((end - 1, SMALL), (end, error)))


def precedence():
    # Leading zero groups are legal even when they make an integer longer
    # than five bytes. Empty RUNs still consume their data byte.
    for n in (0, 127, 128, 16383, 16384):
        inst = b"\0\0\0" + b"\x80" * 8 + var(n)
        yield Case(f"padded-run/{n}", b"", HEADER + window(n, inst, b"AB"), b"B" * n)

    overflow = b"\x90\x80\x80\x80"
    for flag in (SOURCE, TARGET):
        data = b"abcde"
        seg = (flag, len(data), 0)
        # A valid empty window forces a choice between the file planner
        # and the earlier-target fallback before the malformed suffix.
        prefix = HEADER + literal(data) + window(0, segment=seg)

        def framed(inst, addr=b"", literals=b""):
            return window(5, inst, literals, addr, seg)

        # Layout errors precede capacity checks even when no space remains.
        # Instruction errors wait until the window fits.
        for name, body, error in (
            ("segment", window(5, segment=(flag, 6, 0)), "InvalidWindowBounds"),
            ("flags", b"\x07", "InvalidWindowBounds"),
            ("unknown-flags", b"\x0b", "UnsupportedFeature"),
            ("partition", b"\0\x05\x05\0\0\x01\0", "InvalidWindowBounds"),
            ("section-end", b"\0\x05\x05\0\0\0\x80", "TruncatedVarint"),
            ("delta-indicator", b"\0\x02\x05\x01", "UnsupportedFeature"),
        ):
            yield Case(f"layout/{flag}/{name}", data, prefix + body + window(0), error,
                       ((4, SMALL), (5, error)))
        for name, body, error in (
            ("paired-first", framed(b"\xa3"), "Truncated"),
            ("paired-second", framed(b"\xa3", literals=b"x"), "TruncatedVarint"),
            ("size-before-data", framed(b"\x07"), "SizeMismatch"),
            ("size-before-address", framed(b"\x16"), "SizeMismatch"),
            ("length-before-unused", framed(b"", b"x", b"x"), "SizeMismatch"),
            ("unused-address", framed(b"\x06", b"x", data), "InvalidWindowBounds"),
            ("here-zero", framed(b"\x25", b"\0"), "InvalidAddress"),
            ("near-max", framed(b"\x13\0\x35", b"\x04" + var(0xFFFFFFFF)), "InvalidAddress"),
            ("size-end", framed(b"\x01" + overflow, b"\0"), "TruncatedVarint"),
            ("address-end", framed(b"\x15", overflow), "TruncatedVarint"),
            ("address-overflow", framed(b"\x15", overflow + b"\0"), "IntegerOverflow"),
        ):
            yield Case(f"instruction/{flag}/{name}", data, prefix + body + b"\x03", error,
                       ((9, SMALL), (10, error)))


def check(candidate, directory, case):
    try:
        actual, _ = decode_vcdiff(case.source, case.patch, allow_cross_segment_copy=False, profile="v02")
    except VcdiffError as exc:
        actual = exc.code
    if actual != case.expected:
        def describe(value):
            return value if isinstance(value, str) else f"{len(value)} bytes ({value[:12].hex()}...)"

        sys.exit(f"{case.name}: generated {describe(case.expected)}, "
                 f"strict Python decoder returned {describe(actual)}")

    src, patch, out = (directory / f for f in ("source", "patch", "output"))
    src.write_bytes(case.source)
    patch.write_bytes(case.patch)
    runs = [(None, actual), *case.limits]
    if isinstance(actual, bytes):
        runs.append((len(actual), actual))
        if actual:
            runs.append((len(actual) - 1, SMALL))
    for limit, expected in runs:
        name = f"{case.name} capacity={limit if limit is not None else 'default'}"
        command = [candidate, src, patch, out]
        if limit is not None:
            command.append(str(limit))
        out.write_bytes(KEEP)
        # File-backed diagnostics bound memory even for a noisy candidate.
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            try:
                proc = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=stdout,
                                      stderr=stderr, timeout=TIMEOUT)
            except (OSError, subprocess.TimeoutExpired) as exc:
                sys.exit(f"{name}: {exc}")
            stdout.seek(0)
            stderr.seek(0)
            got = proc.returncode, stdout.read(160), stderr.read(160)
        error = isinstance(expected, str)
        want = int(error), b"", f"ERR:{expected}\n".encode() if error else b""
        if got != want:
            sys.exit(f"{name}: expected {want!r}, got {got!r}")
        if not out.is_file():
            sys.exit(f"{name}: destination missing")
        target = KEEP if error else expected
        with out.open("rb") as stream:
            result = stream.read(len(target) + 1)
        if result != target:
            pos = next((i for i, (a, b) in enumerate(zip(result, target)) if a != b),
                       min(len(result), len(target)))
            sys.exit(f"{name}: {'sentinel' if error else 'output'} differs at byte {pos}")
    return len(runs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, type=Path, metavar="PATH")
    candidate = parser.parse_args().candidate.resolve()
    # Rattle needs more than 256 MiB of virtual space even for a one-byte ADD.
    # The generated patches and their expected outputs each fit in 80 KiB.
    for kind, bound in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, 1 << 20),
                        (resource.RLIMIT_AS, 512 << 20)):
        soft, hard = resource.getrlimit(kind)
        if soft == resource.RLIM_INFINITY or soft > bound:
            resource.setrlimit(kind, (bound, hard))
    good = bad = checks = 0
    with tempfile.TemporaryDirectory() as tmp:
        for group in (histories(), copy_boundaries(), precedence()):
            for case in group:
                checks += check(candidate, Path(tmp), case)
                if isinstance(case.expected, bytes):
                    good += 1
                else:
                    bad += 1
    print(f"Passed {checks} generated CLI checks ({good} valid and {bad} invalid patches).")


if __name__ == "__main__":
    main()
