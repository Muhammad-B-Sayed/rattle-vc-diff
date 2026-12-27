#!/usr/bin/env python3
"""Check v02 extensions against Python and xdelta3, optionally testing a CLI too."""

import argparse
import base64
from collections import Counter
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zlib

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import (
    EXTENSIONS, TIMEOUT, VcdiffError, build_window, check_external, decode_vcdiff,
    encode_varint, read_cases, tool_env,
)

HEADER = bytes.fromhex("d6 c3 c4 00 00")
APP = HEADER[:4] + b"\x04"
KEEP = b"preserve\x00this\xfffile"
MISMATCH = "ChecksumMismatch"
SHORT = "OutputTooSmall"


def fixed_cases():
    # Keep the expected first error independent of the implementation and Python.
    limits = {
        "checked_bad_lengths": (0, "InvalidWindowBounds"),
        "checked_short_partition": (0, "InvalidWindowBounds"),
        "checked_short_body": (0, "Truncated"),
        "checked_short_integer": (0, "TruncatedVarint"),
        "checked_instruction_first": (3, SHORT),
        "checked_late_bad": (5, SHORT),
        "checked_late_empty_bad": (4, MISMATCH),
        "checked_before_layout": (1, SHORT),
        "checked_before_flags": (2, MISMATCH),
        "xdelta3_bad_literal": (34, SHORT),
        "xdelta3_bad_checksum": (35, MISMATCH),
    }
    for case, src, patch in read_cases(EXTENSIONS, profile="v02"):
        name, result = case["id"], case["expected"]
        want = result.get("err") or base64.b64decode(result["ok"], validate=True)
        yield name, src, patch, want, None
        if isinstance(want, bytes):
            yield name, src, patch, want, len(want)
            if want:
                yield name, src, patch, SHORT, len(want) - 1
        if name in limits:
            cap, error = limits.pop(name)
            yield name, src, patch, error, cap
    if limits:
        sys.exit(f"Missing bounded fixtures: {sorted(limits)}")


def generated_cases():
    for flags in (1, 2, 5, 6, 7, 0x84):
        yield f"header-{flags}", b"", HEADER[:4] + bytes([flags]), "UnsupportedFeature", 0
    for length, error in [
        (b"", "TruncatedVarint"), (bytes.fromhex("90 80 80 80"), "TruncatedVarint"),
        (encode_varint(2**32), "IntegerOverflow"), (encode_varint(2**32 - 1), "Truncated"),
        (b"\0", "InvalidWindowBounds"),
    ]:
        yield f"app-length-{length.hex()}", b"", APP + length, error, 0

    # A noncanonical length, multi-byte opaque header and an empty checked window.
    empty = build_window(win_ind=0, seg_len=0, seg_pos=0, target_len=0,
                         data=b"", inst=b"", addr=b"", checksum=1)
    yield "long-app", b"", APP + b"\x80\x82\x00" + bytes(range(256)) + empty, b"", 0
    for size in range(4):
        body = bytes(5 + size)
        patch = HEADER + bytes([4, len(body)]) + body + empty
        yield f"short-checksum-{size}", b"", patch, "InvalidWindowBounds", 0
    for body, error in [
        (b"\0", "Truncated"), (b"\1\1", "UnsupportedFeature"),
        (b"\1\0\0\0" + encode_varint(2**32), "IntegerOverflow"),
    ]:
        patch = HEADER + bytes([4, len(body)]) + body + empty
        yield f"delta-{body.hex()}", b"", patch, error, 0

    # Include SIMD tails, the zlib block boundary, modulus and CLI growth boundary.
    for size in (1, 15, 16, 17, 31, 32, 33, 63, 64, 65, 5551, 5552, 5553, 65521, 65537):
        target = b"\xff" * size
        for flip in (0, 1):
            window = build_window(win_ind=0, seg_len=0, seg_pos=0, target_len=size,
                                  data=b"\xff", inst=b"\0" + encode_varint(size), addr=b"",
                                  checksum=zlib.adler32(target) ^ flip)
            yield f"run-{size}-flip-{flip}", b"", HEADER + empty + window, MISMATCH if flip else target, size


def fresh_cases(directory, xdelta):
    src = bytes(range(256)) * 16
    insert = b"\xfa\x9b\x00\x08"
    target = src[:2048] + insert + src[2048:]
    (directory / "old").write_bytes(src)
    (directory / "new").write_bytes(target)
    subprocess.run([xdelta, "-e", "-S", "none", "-s", "old", "new", "delta"],
                   env=tool_env(), timeout=TIMEOUT, check=True, cwd=directory)
    patch = (directory / "delta").read_bytes()
    checksum = zlib.adler32(target).to_bytes(4, "big")
    if not patch.startswith(APP) or patch.count(checksum) != 1 or patch.count(insert) != 1:
        sys.exit("fresh: expected an app header, unique checksum and literal in xdelta3 output")
    yield "fresh", src, patch, target, None
    yield "fresh-short", src, patch, SHORT, len(target) - 1
    for label, needle in (("checksum", checksum), ("literal", insert)):
        at = patch.index(needle)
        damaged = patch[:at] + bytes([patch[at] ^ 1]) + patch[at + 1:]
        yield "fresh-" + label, src, damaged, MISMATCH, None
    yield "fresh-source", bytes([src[0] ^ 1]) + src[1:], patch, MISMATCH, None


def check_cli(candidate, directory, label, source, patch, want, capacity, alias):
    src, delta, out = (directory / f for f in ("source", "patch", "output"))
    out.unlink(missing_ok=True)
    src.write_bytes(source)
    delta.write_bytes(patch)
    if alias:
        os.link(src if alias == "source" else delta, out)
    else:
        out.write_bytes(KEEP)
    before = out.stat()
    command = [candidate, src, delta, out]
    if capacity is not None:
        command.append(str(capacity))
    try:
        result = subprocess.run(command, capture_output=True, env=tool_env(), timeout=TIMEOUT,
                                stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        sys.exit(f"{label}: candidate timed out after {TIMEOUT}s")
    error = isinstance(want, str)
    diagnostic = f"ERR:{want}\n".encode() if error else b""
    if (result.returncode, result.stdout, result.stderr) != (int(error), b"", diagnostic):
        sys.exit(f"{label}: expected exit {int(error)} stderr={diagnostic!r}, got "
                 f"{result.returncode} stdout={result.stdout[:100]!r} stderr={result.stderr[:200]!r}")
    if error:
        want = {"source": source, "patch": patch, None: KEEP}[alias]
        if not out.is_file() or not os.path.samestat(before, out.stat()):
            sys.exit(f"{label}: removed or replaced output on error")
    if not out.is_file() or out.stat().st_size != len(want) or out.read_bytes() != want:
        sys.exit(f"{label}: incorrect output or clobbered destination")
    if error and (src.read_bytes() != source or delta.read_bytes() != patch):
        sys.exit(f"{label}: modified input on error")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, help="also check SOURCE PATCH OUTPUT [CAPACITY_BYTES]")
    parser.add_argument("--xdelta3", type=Path, default=ROOT / "build/references/xdelta3")
    args = parser.parse_args()
    xdelta = args.xdelta3.resolve()
    counts = Counter()
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        for group in (fixed_cases(), generated_cases(), fresh_cases(directory, xdelta)):
            for name, src, patch, want, cap in group:
                label = f"{name} capacity={cap}"
                try:
                    actual, _ = decode_vcdiff(src, patch, profile="v02", capacity=cap)
                except VcdiffError as exc:
                    actual = exc.code
                if actual != want:
                    sys.exit(f"{label}: Python expected {str(want)[:80]}, got {str(actual)[:80]}")
                counts["python"] += 1
                if name.startswith("fresh") and cap is None:
                    expected = ({"reject": "target window checksum mismatch"} if want == MISMATCH
                                else {"ok": base64.b64encode(want).decode()})
                    check_external("xdelta3", xdelta, src, patch, expected)
                    counts["xdelta3"] += 1
                if args.candidate:
                    aliases = (None, "source", "patch") if want == MISMATCH or name == "fresh" else (None,)
                    for alias in aliases:
                        check_cli(args.candidate.absolute(), directory, f"{label} alias={alias}",
                                  src, patch, want, cap, alias)
                        counts["candidate"] += 1
    print("Passed v02 checks", dict(counts))


if __name__ == "__main__":
    main()
