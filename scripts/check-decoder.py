#!/usr/bin/env python3
"""Check bounded decoding, target COPY expansion and fresh xdelta3 patches."""

import argparse
import base64
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import (
    BUNDLED, DEFAULT_CODE_TABLE, TIMEOUT, build_window, check_external, encode_varint,
    python_result, read_cases, tool_env,
)

XDELTA = ROOT / "build/references/xdelta3"
VCDIFF = ROOT / "build/references/vcdiff"
SENTINEL = b"keep this output\x00\xff"
BOUNDARIES = (1, 2, 3, 7, 8, 15, 16, 31, 32, 33, 63, 64, 65)


def bounded_cases():
    fixtures = {c["id"]: (src, patch, c["expected"]) for c, src, patch in read_cases(BUNDLED)}
    # Match the nine decode_bounded proofs in check-format-spec.py.
    for name, capacity, override in [
        ("overlapping_copy", 8, None),
        ("overlapping_copy", 7, None),
        ("bad_magic_short", 7, "InvalidMagic"),
        ("bad_partition", 0, None),
        ("here_zero", 4, "OutputTooSmall"),
        ("here_zero", 5, None),
        ("prior_target", 13, None),
        ("prior_target", 12, None),
        ("prior_target_bounds", 7, "OutputTooSmall"),
    ]:
        if name == "bad_magic_short":
            src, patch, _ = fixtures["overlapping_copy"]
            yield name, src, b"\x00" + patch[1:], override, capacity
            continue
        src, patch, result = fixtures[name]
        expected = result.get("err") or base64.b64decode(result["ok"], validate=True)
        yield name, src, patch, override or expected, capacity


def copy_cases():
    for source in (b"", bytes(range(150))):
        for n in BOUNDARIES:
            for period, size in ((3, n), (n, 65537)):
                # ADD a prefix and seed, then COPY SELF starting inside the target.
                seed = bytes((i * 197) % 256 for i in range(period))
                data = b"\xffZ" + seed
                expected = data + (seed * ((size + period - 1) // period))[:size]
                window = build_window(
                    win_ind=int(bool(source)), seg_len=len(source), seg_pos=0,
                    target_len=len(expected), data=data,
                    inst=b"\x01" + encode_varint(len(data)) + b"\x13" + encode_varint(size),
                    addr=encode_varint(len(source) + 2),
                )
                name = f"source={len(source)} period={period} copy={size}"
                patch = b"\xd6\xc3\xc4\x00\x00" + window
                yield name, source, patch, expected, None
                if size == 65537 and period == 3:
                    for capacity in (len(expected) - 1, len(expected)):
                        yield name, source, patch, expected, capacity


def run(name, command, **kwargs):
    try:
        return subprocess.run(command, capture_output=True, env=tool_env(), timeout=TIMEOUT, **kwargs)
    except subprocess.TimeoutExpired:
        sys.exit(f"{name}: timed out after {TIMEOUT}s")
    except OSError as exc:
        sys.exit(f"{name}: {exc}")


def encoded_cases(directory, xdelta):
    source = bytes(range(256)) * 16
    src = directory / "dictionary"
    src.write_bytes(source)
    for name, target in [
        ("splice", source[:507] + b"\x00\xffinsert" + source[1031:]),
        ("reorder", source[2311:] + source[:2311]),
        ("repeat", source[:511] + b"a\x00b\xffc" * 819 + source[-171:]),
    ]:
        proc = run(name, [xdelta, "-e", "-D", "-S", "none", "-A", "-n", "-c", "-s", src],
                   input=target)
        if proc.returncode:
            sys.exit(f"{name}: xdelta3 exit {proc.returncode}, stderr={proc.stderr[:200]!r}")
        yield name, source, proc.stdout, target, None


def all_codes(xdelta, vcdiff):
    """One patch with a fresh dictionary window for every default opcode."""
    source = bytes((i * 197 + i // 256) % 256 for i in range(1024))
    patch = bytearray(b"\xd6\xc3\xc4\0\0")
    target = bytearray()
    for code, pair in enumerate(DEFAULT_CODE_TABLE):
        # Prime all four NEAR slots and each SAME bank with distinct addresses.
        seeds = (193, 449, 705, 129)
        inst = bytearray([20] * len(seeds))  # COPY SELF, length 4
        addr = bytearray()
        data = bytearray()
        window = bytearray()
        for offset in seeds:
            addr += encode_varint(offset)
            window += source[offset:offset + 4]
        inst.append(code)
        for op, size, mode in pair:
            if op == "NOOP":
                continue
            if size == 0:
                size = 131
                inst += encode_varint(size)
            if op == "COPY":
                if mode >= 6:
                    offset = seeds[mode - 6]
                    addr.append(offset % 256)
                elif mode >= 2:
                    offset = seeds[mode - 2] + 9
                    addr += encode_varint(9)
                else:
                    offset = 137
                    here = len(source) + len(window)
                    addr += encode_varint(offset if mode == 0 else here - offset)
                window += source[offset:offset + size]
            elif op == "ADD":
                data += bytes(range(size))
                window += bytes(range(size))
            else:
                assert op == "RUN"
                data.append(201)
                window += bytes([201]) * size
        patch += build_window(win_ind=1, seg_len=len(source), seg_pos=0, target_len=len(window),
                              data=data, inst=inst, addr=addr)
        target += window
    want = {"ok": base64.b64encode(target).decode()}
    if python_result(source, patch) != want:
        sys.exit("all codes: Python disagrees with generated target")
    for name, program in (("xdelta3", xdelta), ("open_vcdiff", vcdiff)):
        check_external(name, program, source, patch, want)
    yield "all 256 codes", source, patch, target, len(target)


def shortened_patches(profile='v01'):
    """Cut every fixed patch at each possible offset, keeping valid prefixes too."""
    seen = set()
    for case, source, patch in read_cases(BUNDLED, profile=profile):
        for end in range(len(patch)):
            prefix = patch[:end]
            if (source, prefix) in seen:
                continue
            seen.add((source, prefix))
            result = python_result(source, prefix, profile=profile)
            expected = result.get("err") or base64.b64decode(result["ok"], validate=True)
            yield f"{case['id']} prefix={end}", source, prefix, expected, None


def check(candidate, directory, name, source, patch, expected, capacity):
    src, delta, out = (directory / f for f in ("source", "patch", "output"))
    src.write_bytes(source)
    delta.write_bytes(patch)
    out.write_bytes(SENTINEL)
    command = [candidate, src, delta, out]
    if capacity is not None:
        name += f" capacity={capacity}"
        command.append(str(capacity))
        if isinstance(expected, bytes) and len(expected) > capacity:
            expected = "OutputTooSmall"
    proc = run(name, command, stdin=subprocess.DEVNULL)
    error = isinstance(expected, str)
    stderr = f"ERR:{expected}\n".encode() if error else b""
    if (proc.returncode, proc.stdout, proc.stderr) != (int(error), b"", stderr):
        sys.exit(f"{name}: expected exit {int(error)}, stderr={stderr!r}, got exit "
                 f"{proc.returncode}, stdout={proc.stdout[:100]!r}, stderr={proc.stderr[:200]!r}")
    want = SENTINEL if error else expected
    if not out.is_file():
        sys.exit(f"{name}: missing output file")
    with out.open("rb") as stream:
        actual = stream.read(len(want) + 1)
    if actual != want:
        offset = next((i for i, (a, b) in enumerate(zip(actual, want)) if a != b),
                      min(len(actual), len(want)))
        label = "sentinel" if error else "output"
        sys.exit(f"{name}: {label} differs at byte {offset}, expected "
                 f"{want[offset:offset+8].hex()!r}, got {actual[offset:offset+8].hex()!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True, metavar="PATH")
    parser.add_argument("--xdelta3", type=Path, default=XDELTA)
    parser.add_argument("--open-vcdiff", type=Path, default=VCDIFF)
    args = parser.parse_args()
    candidate = args.candidate.absolute()
    counts = []
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        for group in (bounded_cases(), copy_cases(), encoded_cases(directory, args.xdelta3),
                      all_codes(args.xdelta3, args.open_vcdiff), shortened_patches("v02")):
            count = 0
            for case in group:
                check(candidate, directory, *case)
                count += 1
            counts.append(count)
    print(f"Passed {sum(counts)} decoder checks ({counts[0]} bounded, "
          f"{counts[1]} target COPY, {counts[2]} xdelta3, {counts[3]} all-code patch, "
          f"{counts[4]} shortened patches).")


if __name__ == "__main__":
    main()
