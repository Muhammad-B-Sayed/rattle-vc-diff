#!/usr/bin/env python3
"""Check the Phase 1 executable or the independent AnTT number definition.

stdin is a little-endian u64 offset followed by the input bytes. On exit 0,
stdout must be 01 (truncated), 02 (overflow), or 00 followed by the decoded
u32 and absolute next u64 offset, both little-endian.
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import BUNDLED, VcdiffError, decode_varint, read_cases

TRUNCATED = b"\x01"
OVERFLOW = b"\x02"


def success(value, next_offset):
    return struct.pack("<BIQ", 0, value, next_offset)


# These expectations are independent of the Python decoder.
KNOWN = [
    (b"", 0, TRUNCATED),
    (b"\x00", 1, TRUNCATED),
    (b"\x00", 2, TRUNCATED),
    (b"\x01", 1 << 32, TRUNCATED),
    (b"\x01", (1 << 64) - 1, TRUNCATED),
    (b"\x00", 0, success(0, 1)),
    (b"\x7f", 0, success(127, 1)),
    (b"\x81\x00", 0, success(128, 2)),
    (b"\xff\x7f", 0, success(16383, 2)),
    (b"\x81\x80\x00", 0, success(16384, 3)),
    (b"\x00\x82\x01\xff\xff", 1, success(257, 3)),
    (b"\xff" * 5 + b"\x00", 5, success(0, 6)),
    (b"\x7f" + b"\xff" * 5, 0, success(127, 1)),
    (b"\x87\xff\xff\xff\x7f", 0, success(0x7fffffff, 5)),
    (b"\x88\x80\x80\x80\x00", 0, success(0x80000000, 5)),
    (b"\x8f\xff\xff\xff\x00", 0, success(0xffffff80, 5)),
    (b"\x8f\xff\xff\xff\x7f", 0, success(0xffffffff, 5)),
    (b"\x80" * 4 + b"\x8f\xff\xff\xff\x7f", 0, success(0xffffffff, 9)),
    (b"\x80" * 4 + b"\x90\x80\x80\x80\x00", 0, OVERFLOW),
    (b"\x80" * 8 + b"\x81\x01", 0, success(129, 10)),
    (b"\x80" * 9, 0, TRUNCATED),
    (b"\x81", 0, TRUNCATED),
    # Check overflow only when the next group actually arrives.
    (b"\x90\x80\x80\x80", 0, TRUNCATED),
    (b"\x90\x80\x80\x80\x00", 0, OVERFLOW),
    (b"\x90\x80\x80\x80\x80", 0, OVERFLOW),
    (b"\x8f\xff\xff\xff\xff", 0, TRUNCATED),
    (b"\x8f\xff\xff\xff\xff\x00", 0, OVERFLOW),
]


def oracle_result(data, offset):
    try:
        return success(*decode_varint(data, offset))
    except VcdiffError as exc:
        return {"TruncatedVarint": TRUNCATED, "IntegerOverflow": OVERFLOW}[exc.code]


def oracle_cases():
    # Vary the first group across the five-byte u32 boundary. Try EOF and
    # a terminator at each length, with unrelated bytes before and after.
    for first in (0x80, 0x81, 0x87, 0x8f, 0x90, 0xff):
        groups = bytes([first]) + b"\xae\xd3\x99\xfc\x80"
        for length in range(1, len(groups) + 1):
            for prefix, suffix in [(b"", b"\x00"), (b"", b"\x7f"),
                                   (b"\x00\xff", b""), (b"\x00\xff", b"\x45\xff\x00")]:
                data = prefix + groups[:length] + suffix
                yield data, len(prefix), oracle_result(data, len(prefix))

    # Try every starting point, including EOF and positions inside an integer.
    # The expected result here concerns just the number, even on invalid patches.
    for _, _, data in read_cases(BUNDLED):
        for offset in range(len(data) + 1):
            yield data, offset, oracle_result(data, offset)


def check_candidate(candidate, cases):
    for size in range(8):
        short = subprocess.run([candidate], input=bytes(size), capture_output=True, timeout=5)
        if short.returncode != 1 or short.stdout:
            sys.exit(f"Expected protocol error for {size}-byte header, got exit {short.returncode}")
    for data, offset, expected in cases:
        context = f"offset={offset} input={data.hex() or '<empty>'}"
        try:
            result = subprocess.run(
                [candidate], input=struct.pack("<Q", offset) + data,
                capture_output=True, timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            sys.exit(f"{context}: {exc}")
        if result.returncode != 0 or result.stdout != expected or result.stderr:
            sys.exit(
                f"{context}: expected exit 0 stdout={expected.hex()}, "
                f"got exit {result.returncode} stdout={result.stdout[:32].hex()!r} "
                f"stderr={result.stderr[:256]!r}"
            )


def check_spec(spec, cases):
    """Make AnTT evaluate the actual spec on the same inputs, without the implementation."""
    root = Path(os.environ.get("RATTLE_ROOT", ROOT.parent / "_toolchains/rattle")).resolve()
    antt = root / "rattle/build/cargo/release/antt"
    if not antt.is_file():
        sys.exit(f"Missing bootstrapped AnTT checker: {antt}")
    with tempfile.TemporaryDirectory() as directory:
        project = Path(directory)
        src = project / "src"
        # Reproduce the module path that Rattle gives the proof files.
        module = src / "integers/specs"
        module.mkdir(parents=True)
        (src / "Lib.antt").write_text("pub mod integers\n")
        (src / "integers.antt").write_text("pub mod specs\n")
        shutil.copyfile(spec, module / "Digits.antt")
        shutil.copyfile(ROOT / "integers/specs/Lemmas.antt", module / "Lemmas.antt")
        (project / "antt-project.json").write_text(json.dumps({
            "name": "Rattle",
            "mounts": {"std": str(root / "antt/lib"), "native": str(root / "antt/lib/native")},
            "native-extensions": ["nat"],
        }))
        with (module / "Lib.antt").open("w") as out:
            out.write("pub mod Digits\npub mod Lemmas\nfrom Digits use read, number, overflow, truncated\n")
            out.write("from std.List use [], ◌∷◌\nfrom std.Path use refl, ◌≡◌\n")
            for i, (data, offset, expected) in enumerate(cases):
                digits = "[ " + ", ".join(map(str, data)) + " ]" if data else "[]"
                if expected == TRUNCATED:
                    answer = "truncated"
                elif expected == OVERFLOW:
                    answer = "overflow"
                else:
                    value, end = struct.unpack("<IQ", expected[1:])
                    answer = f"number {value} {end}"
                out.write(f"\ncase{i} : read {digits} {offset} ≡ {answer}\ncase{i} = refl\n")
        # The compiler bootstrap must never share a writable cache with these checks.
        result = subprocess.run([antt, "check", "-j", "1", "--no-cache", "src"], cwd=project)
        if result.returncode:
            sys.exit(result.returncode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--candidate", type=Path, help="path to the test executable")
    target.add_argument("--spec", type=Path, help="path to integers/specs/Digits.antt")
    args = parser.parse_args()
    for data, offset, expected in KNOWN:
        if oracle_result(data, offset) != expected:
            sys.exit(f"Oracle disagrees with fixed case offset={offset} input={data.hex()}")
    cases = KNOWN + list(oracle_cases())
    if args.spec:
        check_spec(args.spec, cases)
    else:
        check_candidate(args.candidate.absolute(), cases)
    print(f"Passed {len(cases)} varint cases ({len(KNOWN)} fixed, {len(cases) - len(KNOWN)} oracle).")


if __name__ == "__main__":
    main()
