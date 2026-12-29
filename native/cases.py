#!/usr/bin/env python3
"""Export test inputs and independent expected results for native replay."""
import argparse
import base64
from pathlib import Path
import runpy
import struct
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import BUNDLED, python_result, read_cases


def expected(result):
    return result["err"] if "err" in result else base64.b64decode(result["ok"], validate=True)


def records(directory):
    for item, source, patch in read_cases(BUNDLED, profile="v02"):
        yield item["id"], source, patch, expected(item["expected"]), None
    c = runpy.run_path(str(ROOT / "scripts/check-decoder.py"))
    yield from c["bounded_cases"]()
    yield from c["copy_cases"]()
    yield from c["encoded_cases"](directory, c["XDELTA"])
    yield from c["all_codes"](c["XDELTA"], c["VCDIFF"])
    yield from c["shortened_patches"]("v02")
    for item, source, original in read_cases(BUNDLED, profile="v02"):
        for index in range(len(original) * 8):
            patch = bytearray(original)
            patch[index // 8] ^= 1 << (index % 8)
            result = python_result(source, bytes(patch), profile="v02")
            yield f"{item['id']} bit {index}", source, patch, expected(result), None


def write(path):
    with tempfile.TemporaryDirectory() as tmp, path.open("wb") as f:
        f.write(b"RV02")
        for n, (name, src, patch, result, limit) in enumerate(records(Path(tmp)), 1):
            if not isinstance(result, str) and limit is not None and len(result) > limit:
                result = "OutputTooSmall"
            message = f"ERR:{result}\n".encode() if isinstance(result, str) else b""
            f.write(struct.pack("<Q", limit if limit is not None else 2**64-1))
            for data in (name.encode(), src, patch, message, b"" if message else result):
                f.write(struct.pack("<I", len(data)))
                f.write(data)
    if n != 12445:
        sys.exit(f"Expected 12,445 cases, got {n}")
    print(f"{n} test records written")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    write(parser.parse_args().output)
