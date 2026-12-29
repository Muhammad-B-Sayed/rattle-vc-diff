#!/usr/bin/env python3
"""Exercise both Rust file paths with identical expected results."""
import argparse
import base64
from pathlib import Path
import runpy
import tempfile
import zipfile

from cases import ROOT, records
from oracle.run_diff import build_window, check_external, encode_varint as var

REF = runpy.run_path(str(ROOT / "scripts/check-decoder.py"))
HEADER = bytes.fromhex("d6c3c40000")
PAGE = 32768


def literal(data, split):
    # Splitting off one fixed ADD makes the instruction stream one byte longer.
    codes = b"\x01" + var(len(data) - int(split)) + (b"\x02" if split else b"")
    return build_window(win_ind=0, seg_len=0, seg_pos=0, target_len=len(data),
                        data=data, inst=codes, addr=b"")


def boundary_cases():
    _, source, patch, answer, _ = next(REF["all_codes"](REF["XDELTA"], REF["VCDIFF"]))
    # An extra source suffix leaves the original segments unchanged and keeps
    # the dense decoder's first scratch estimate above the full answer size.
    source += bytes(PAGE)
    data = bytes(range(256)) * 128
    overhead = len(literal(data, False)) - len(data)
    data = data[:PAGE - 1 - len(patch) - overhead]
    expected = bytes(answer) + data
    for split in (False, True):
        delta = bytes(patch) + literal(data, split)
        if len(delta) != PAGE - 1 + int(split):
            raise SystemExit("Review the threshold cases after changing the all-code fixture")
        for name, ref in (("xdelta3", REF["XDELTA"]), ("open_vcdiff", REF["VCDIFF"])):
            check_external(name, ref, source, delta, {"ok": base64.b64encode(expected).decode()})
        yield source, delta, expected


def check(args, directory):
    files = {}
    for source, patch, answer in boundary_cases():
        name = f"{len(patch)}.vcdiff"
        files.update({"old.bin": source, name: patch, "expected.bin": answer})
        for cap in (len(answer), len(answer) - 1):
            REF["check"](args.candidate, directory, name, source, patch, answer, cap)
        REF["check"](args.candidate, directory, name, source, patch + b"\x03",
                     "InvalidWindowBounds", len(answer))
    if args.export:
        with zipfile.ZipFile(args.export, "w", compression=zipfile.ZIP_DEFLATED) as out:
            for name, data in files.items():
                out.writestr(name, data)
    print("All 256 opcodes at 32767 and 32768 patch bytes passed, including limit and late-error checks.")

    # A neutral window emits zero bytes. A permitted run of leading zero
    # groups makes its target length long enough to select the dense path.
    # No earlier output moves and no later instruction can see its cache.
    empty = b"\x00" + var(PAGE + 5) + b"\x80" * PAGE + bytes(5)
    valid = rejected = 0
    for name, source, patch, expected, cap in records(directory):
        if not patch.startswith(HEADER) or len(patch) == len(HEADER):
            continue
        if len(source) > PAGE * 64 or len(patch) >= PAGE:
            raise SystemExit(f"Review {name}: source or patch no longer crosses the dense threshold")
        changed = HEADER + empty + patch[len(HEADER):]
        REF["check"](args.candidate, directory, name, source, changed, expected, cap)
        if not isinstance(expected, str) and (cap is None or len(expected) <= cap):
            valid += 1
        else:
            rejected += 1
    if (valid, rejected) != (844, 7462):
        raise SystemExit(f"Unexpected replay totals: {valid} successes and {rejected} rejections")
    print(f"Dense replay matched {valid} successful results and {rejected} expected rejections.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, default=ROOT / "native/target/release/rattle-vcdiff-native")
    parser.add_argument("--export", type=Path, help="also save the two boundary fixtures for desktop checks")
    with tempfile.TemporaryDirectory() as tmp:
        check(parser.parse_args(), Path(tmp))
