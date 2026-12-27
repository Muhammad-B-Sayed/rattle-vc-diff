#!/usr/bin/env python3
"""Check fixed VCDIFF patches against Python, live reference tools and a candidate."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple


class VcdiffError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def build_default_code_table() -> List[Tuple[Tuple[str, int, int], Tuple[str, int, int]]]:
    """RFC 3284 Section 5.6 default 256-entry instruction code table."""
    table: List[Tuple[Tuple[str, int, int], Tuple[str, int, int]]] = []
    noop = ("NOOP", 0, 0)
    # 0: RUN size 0
    table.append((("RUN", 0, 0), noop))
    # 1..18: ADD sizes 0..17
    for size in range(0, 18):
        table.append((("ADD", size, 0), noop))
    # 19..162: COPY mode 0..8, sizes 0, 4..18 (16 entries per mode * 9 modes = 144)
    for mode in range(0, 9):
        table.append((("COPY", 0, mode), noop))
        for size in range(4, 19):
            table.append((("COPY", size, mode), noop))
    # 163..234: ADD size 1..4 + COPY mode 0..5, size 4..6 (4 * 6 * 3 = 72)
    for mode in range(0, 6):
        for add_size in range(1, 5):
            for copy_size in range(4, 7):
                table.append((("ADD", add_size, 0), ("COPY", copy_size, mode)))
    # 235..246: ADD size 1..4 + COPY mode 6..8, size 4 (3 * 4 = 12)
    for mode in range(6, 9):
        for add_size in range(1, 5):
            table.append((("ADD", add_size, 0), ("COPY", 4, mode)))
    # 247..255: COPY mode 0..8, size 4 + ADD size 1 (9)
    for mode in range(0, 9):
        table.append((("COPY", 4, mode), ("ADD", 1, 0)))
    assert len(table) == 256, f"Expected 256 entries, got {len(table)}"
    return table


DEFAULT_CODE_TABLE = build_default_code_table()


def encode_varint(n: int) -> bytes:
    if n < 0:
        raise ValueError("negative varint")
    chunks = [n & 0x7F]
    n >>= 7
    while n > 0:
        chunks.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(chunks))


def decode_varint(buf: bytes, offset: int, end: Optional[int] = None) -> Tuple[int, int]:
    limit = len(buf) if end is None else min(end, len(buf))
    val = 0
    while True:
        if not 0 <= offset < limit:
            raise VcdiffError("TruncatedVarint", "EOF while reading base-128 integer")
        b = buf[offset]
        offset += 1
        val = (val << 7) | (b & 0x7F)
        if val > 0xFFFFFFFF:
            raise VcdiffError("IntegerOverflow", "Varint exceeded u32::MAX")
        if (b & 0x80) == 0:
            return val, offset


@dataclass
class AddressCache:
    s_near: int = 4
    s_same: int = 3
    near: List[int] = field(init=False)
    next_slot: int = 0
    same: List[int] = field(init=False)

    def __post_init__(self) -> None:
        self.near = [0] * self.s_near
        self.same = [0] * (self.s_same * 256)

    def update(self, addr: int) -> None:
        if self.s_near > 0:
            self.near[self.next_slot] = addr
            self.next_slot = (self.next_slot + 1) % self.s_near
        if self.s_same > 0:
            self.same[addr % (self.s_same * 256)] = addr

    def decode(self, here: int, mode: int, addrs: bytes, pos: int) -> Tuple[int, int]:
        if mode == 0:  # VCD_SELF
            addr, pos = decode_varint(addrs, pos)
        elif mode == 1:  # VCD_HERE
            delta, pos = decode_varint(addrs, pos)
            if delta > here:
                raise VcdiffError("InvalidAddress", f"HERE delta {delta} > here {here}")
            addr = here - delta
        elif 2 <= mode < 2 + self.s_near:
            delta, pos = decode_varint(addrs, pos)
            addr = self.near[mode - 2] + delta
        elif 2 + self.s_near <= mode < 2 + self.s_near + self.s_same:
            if pos >= len(addrs):
                raise VcdiffError("Truncated", "EOF reading SAME address byte")
            b = addrs[pos]
            pos += 1
            m = mode - (2 + self.s_near)
            addr = self.same[m * 256 + b]
        else:
            raise VcdiffError("InvalidAddress", f"Unknown address mode {mode}")
        if addr < 0 or addr >= here:
            raise VcdiffError("InvalidAddress", f"Decoded address {addr} out of range [0, {here})")
        self.update(addr)
        return addr, pos


def decode_vcdiff(
    source: bytes,
    patch: bytes,
    *,
    allow_cross_segment_copy: bool = False,
    profile: str = "v01",
    capacity: Optional[int] = None,
) -> Tuple[bytes, dict]:
    """Return (output_bytes, checkpoints), optionally with a caller's output limit."""
    if profile not in ("v01", "v02"):
        raise ValueError(f"Unknown profile: {profile}")
    if capacity is not None and capacity < 0:
        raise ValueError("Negative output capacity")
    extensions = profile == "v02"
    checkpoints: dict = {"header": None, "windows": []}
    if len(patch) < 5:
        raise VcdiffError("Truncated", "Patch shorter than 5-byte header")
    if patch[0:3] != b"\xD6\xC3\xC4":
        raise VcdiffError("InvalidMagic", f"Bad magic: {patch[0:3].hex()}")
    if patch[3] != 0x00:
        raise VcdiffError("UnsupportedVersion", f"Version {patch[3]} != 0")
    hdr_ind = patch[4]
    if hdr_ind != 0 and not (extensions and hdr_ind == 4):
        raise VcdiffError("UnsupportedFeature", f"Unsupported Hdr_Indicator 0x{hdr_ind:02x}")
    checkpoints["header"] = {"version": 0, "hdr_indicator": hdr_ind}
    pos = 5
    if hdr_ind & 4:
        app_len, pos = decode_varint(patch, pos)
        pos += app_len
        if pos > len(patch):
            raise VcdiffError("Truncated", "Application header exceeds patch length")
        checkpoints["header"]["app_len"] = app_len
    if pos == len(patch):
        raise VcdiffError("InvalidWindowBounds", "Expected at least one window")

    full_target = bytearray()

    while pos < len(patch):
        win_ind = patch[pos]
        pos += 1
        if win_ind & ~(0x07 if extensions else 0x03):
            raise VcdiffError("UnsupportedFeature", f"Unsupported Win_Indicator 0x{win_ind:02x}")
        if (win_ind & 0x03) == 0x03:
            raise VcdiffError("InvalidWindowBounds", "Both VCD_SOURCE and VCD_TARGET set")

        seg_len = 0
        seg_pos = 0
        if win_ind & 0x01:  # VCD_SOURCE
            seg_len, pos = decode_varint(patch, pos)
            seg_pos, pos = decode_varint(patch, pos)
            if seg_pos + seg_len > len(source):
                raise VcdiffError("InvalidWindowBounds", "Source segment out of bounds")
            seg_bytes = source[seg_pos : seg_pos + seg_len]
        elif win_ind & 0x02:  # VCD_TARGET
            seg_len, pos = decode_varint(patch, pos)
            seg_pos, pos = decode_varint(patch, pos)
            if seg_pos + seg_len > len(full_target):
                raise VcdiffError("InvalidWindowBounds", "Target segment out of bounds")
            seg_bytes = bytes(full_target[seg_pos : seg_pos + seg_len])
        else:
            seg_bytes = b""

        delta_len, pos = decode_varint(patch, pos)
        delta_end = pos + delta_len
        if delta_end > len(patch):
            raise VcdiffError("Truncated", "Window delta exceeds patch length")

        target_win_len, pos = decode_varint(patch, pos, delta_end)
        if pos >= delta_end:
            raise VcdiffError("Truncated", "Missing Delta_Indicator")
        delta_ind = patch[pos]
        pos += 1
        if delta_ind != 0x00:
            raise VcdiffError("UnsupportedFeature", f"Compressed delta sections (0x{delta_ind:02x})")

        data_len, pos = decode_varint(patch, pos, delta_end)
        inst_len, pos = decode_varint(patch, pos, delta_end)
        addr_len, pos = decode_varint(patch, pos, delta_end)
        # xdelta3 counts four fixed-width bytes inside the declared delta.
        checksum_len = 4 if win_ind & 4 else 0
        if pos + checksum_len + data_len + inst_len + addr_len != delta_end:
            raise VcdiffError("InvalidWindowBounds", "Section lengths do not partition delta window")
        if capacity is not None and len(full_target) + target_win_len > capacity:
            raise VcdiffError("OutputTooSmall", "Window exceeds remaining output capacity")

        checksum = None
        if checksum_len:
            checksum = int.from_bytes(patch[pos:pos + checksum_len], "big")
            pos += checksum_len
        data_sec = patch[pos : pos + data_len]
        pos += data_len
        inst_sec = patch[pos : pos + inst_len]
        pos += inst_len
        addr_sec = patch[pos : pos + addr_len]
        pos += addr_len

        d_pos = 0
        i_pos = 0
        a_pos = 0
        cache = AddressCache()
        win_out = bytearray()
        inst_log = []

        while i_pos < len(inst_sec):
            opcode = inst_sec[i_pos]
            i_pos += 1
            for op, size, mode in DEFAULT_CODE_TABLE[opcode]:
                if op == "NOOP":
                    continue
                if size == 0:
                    size, i_pos = decode_varint(inst_sec, i_pos)
                if len(win_out) + size > target_win_len:
                    raise VcdiffError("SizeMismatch", "Instruction overflows target window")

                if op == "ADD":
                    if d_pos + size > len(data_sec):
                        raise VcdiffError("Truncated", "ADD overflows data section")
                    win_out.extend(data_sec[d_pos : d_pos + size])
                    d_pos += size
                    inst_log.append(["ADD", size])
                elif op == "RUN":
                    if d_pos + 1 > len(data_sec):
                        raise VcdiffError("Truncated", "RUN missing byte in data section")
                    win_out.extend(bytes([data_sec[d_pos]]) * size)
                    d_pos += 1
                    inst_log.append(["RUN", size])
                elif op == "COPY":
                    here = seg_len + len(win_out)
                    addr, a_pos = cache.decode(here, mode, addr_sec, a_pos)
                    if addr < seg_len:
                        if addr + size > seg_len and not allow_cross_segment_copy:
                            raise VcdiffError(
                                "CrossSegmentCopy",
                                f"COPY [{addr}, {addr + size}) spans source boundary {seg_len}",
                            )
                        for k in range(size):
                            idx = addr + k
                            if idx < seg_len:
                                win_out.append(seg_bytes[idx])
                            else:
                                win_out.append(win_out[idx - seg_len])
                    else:
                        t_off = addr - seg_len
                        for k in range(size):
                            win_out.append(win_out[t_off + k])
                    inst_log.append(["COPY", size, mode, addr])

        if len(win_out) != target_win_len:
            raise VcdiffError(
                "SizeMismatch", f"Produced {len(win_out)} bytes, expected {target_win_len}"
            )
        if d_pos != data_len or a_pos != addr_len:
            raise VcdiffError("InvalidWindowBounds", "Unused data or addresses in window")
        if checksum is not None and zlib.adler32(win_out) != checksum:
            raise VcdiffError("ChecksumMismatch", "Target window checksum mismatch")
        checkpoints["windows"].append(
            {
                "win_ind": win_ind,
                "seg_len": seg_len,
                "target_win_len": target_win_len,
                "inst_count": len(inst_log),
                "inst_stream": inst_log,
            }
        )
        full_target.extend(win_out)

    return bytes(full_target), checkpoints


def build_window(
    *,
    win_ind: int,
    seg_len: int,
    seg_pos: int,
    target_len: int,
    data: bytes,
    inst: bytes,
    addr: bytes,
    checksum: Optional[int] = None,
) -> bytes:
    if checksum is not None:
        win_ind |= 4
    body = (
        encode_varint(target_len)
        + b"\x00"
        + encode_varint(len(data))
        + encode_varint(len(inst))
        + encode_varint(len(addr))
        + (b"" if checksum is None else checksum.to_bytes(4, "big"))
        + data
        + inst
        + addr
    )
    prefix = bytes([win_ind])
    if win_ind & 0x03:
        prefix += encode_varint(seg_len) + encode_varint(seg_pos)
    return prefix + encode_varint(len(body)) + body


BUNDLED = Path(__file__).resolve().parents[1] / "corpus" / "rfc3284"
EXTENSIONS = BUNDLED.parent / "v02"
# Both legacy fixtures ADD one literal 'a'. Only the zero-length app header
# or the valid checksum (0x00620062) caused v01 to reject them.
V02_EXPECTED = {"app_header": {"ok": "YQ=="}, "adler32": {"ok": "YQ=="}}
TIMEOUT = 5


def decode_field(value, name, key):
    if not isinstance(value, str):
        raise ValueError(f"{name}: missing or invalid {key}")
    try:
        return base64.b64decode(value, validate=True)
    except ValueError as exc:
        raise ValueError(f"{name}: invalid base64 in {key}") from exc


def fixture_files(path: Path):
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    if not files:
        raise ValueError(f"No JSON fixtures in {path}")
    if path.resolve() in (BUNDLED, EXTENSIONS) or (path / "SHA256SUMS").is_file():
        # A missing file must not silently reduce the number of passing cases.
        manifest = (path / "SHA256SUMS").read_text().splitlines()
        actual = [f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}" for f in files]
        if sorted(actual) != sorted(manifest):
            raise ValueError("Bundled fixtures differ from SHA256SUMS")
    return files


def read_cases(path: Path, *, profile="v01"):
    if profile not in ("v01", "v02"):
        raise ValueError(f"Unknown profile: {profile}")
    files = fixture_files(path)
    if profile == "v02" and path.resolve() == BUNDLED:
        files.extend(fixture_files(EXTENSIONS))
    seen = set()
    for file in files:
        cases = json.loads(file.read_text())
        if not isinstance(cases, list) or not cases:
            raise ValueError(f"{file}: expected a nonempty list of cases")
        for case in cases:
            if not isinstance(case, dict) or not isinstance(case.get("id"), str):
                raise ValueError(f"{file}: missing case ID")
            name = case["id"]
            if not name.strip() or name in seen:
                raise ValueError(f"{file}: empty or duplicate case ID {name!r}")
            seen.add(name)
            for key in ("expected", "xdelta3", "open_vcdiff"):
                if key != "expected" and key not in case:
                    continue
                result = case.get(key)
                error_key = "err" if key == "expected" else "reject"
                if not isinstance(result, dict) or set(result) not in ({"ok"}, {error_key}):
                    raise ValueError(f"{name}: invalid or missing {key}")
                if "ok" in result:
                    decode_field(result["ok"], name, f"{key}.ok")
                elif not isinstance(result[error_key], str) or not result[error_key].strip():
                    raise ValueError(f"{name}: empty {key} error")
            source = decode_field(case.get("source_b64"), name, "source_b64")
            patch = decode_field(case.get("patch_b64"), name, "patch_b64")
            if profile == "v02" and name in V02_EXPECTED and file.resolve().parent == BUNDLED:
                case["expected"] = V02_EXPECTED[name].copy()
            yield case, source, patch


def python_result(source: bytes, patch: bytes, *, permissive=False, profile="v01", capacity=None):
    try:
        out, _ = decode_vcdiff(source, patch, allow_cross_segment_copy=permissive,
                               profile=profile, capacity=capacity)
    except VcdiffError as exc:
        return {"err": exc.code}
    return {"ok": base64.b64encode(out).decode()}


def tool_env():
    # XDELTA can silently supply flags such as -f, -J or a different dictionary.
    env = os.environ.copy()
    env.pop("XDELTA", None)
    env["LC_ALL"] = "C"
    return env


def find_reference(program: str, version_flag: str, required: bool):
    path = shutil.which(program)
    if path is None:
        if required:
            raise ValueError(f"Required reference executable not found: {program}")
        return None
    proc = subprocess.run(
        [path, version_flag], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        timeout=TIMEOUT, env=tool_env(), check=True,
    )
    lines = proc.stdout.decode(errors="replace").splitlines()
    if not lines:
        raise ValueError(f"{program} reported no version")
    return {"path": path, "version": lines[0], "checked": 0, "passed": 0}


class DecoderCrash(ValueError):
    pass


def check_external(name, program, source, patch, expected):
    with tempfile.TemporaryDirectory() as td:
        src, delta, out = (Path(td) / f for f in ("source", "patch", "output"))
        src.write_bytes(source)
        delta.write_bytes(patch)
        if name == "xdelta3":
            command = [program, "-d", "-D", "-R", "-s", src, delta, out]
        elif name == "open_vcdiff":
            command = [program, "decode", f"--dictionary={src}", f"--delta={delta}", f"--target={out}"]
        else:
            command = [program, src, delta, out]

        proc = subprocess.run(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            timeout=TIMEOUT, env=tool_env(), stdin=subprocess.DEVNULL,
        )
        rc = proc.returncode
        error = proc.stderr.decode(errors="replace").strip()
        if rc < 0 or rc >= 128:
            raise DecoderCrash(f"crash or signal, exit {rc}")
        if "ok" in expected:
            if rc != 0 or not out.is_file():
                raise ValueError(f"expected output, exit {rc}, stderr={error[:300]!r}")
            want = base64.b64decode(expected["ok"], validate=True)
            with out.open("rb") as output:
                if output.read(len(want) + 1) != want:
                    raise ValueError(f"output differs from expected {len(want)} bytes")
        elif "reject" in expected:
            if rc != 1 or expected["reject"] not in error:
                raise ValueError(f"expected {expected!r}, exit {rc}, stderr={error[:300]!r}")
        elif name == "candidate":
            if rc != 1 or error != f"ERR:{expected['err']}":
                raise ValueError(f"expected {expected!r}, exit {rc}, stderr={error[:300]!r}")
        else:
            raise ValueError(f"missing {name} rejection diagnostic")


def run_corpus(args):
    path = BUNDLED if args.selftest else args.corpus
    references = {
        "xdelta3": find_reference(
            args.xdelta3 if args.xdelta3 is not None else "xdelta3", "-V",
            args.require_live or args.require_xdelta3 or args.xdelta3 is not None,
        ),
        "open_vcdiff": find_reference(
            args.open_vcdiff if args.open_vcdiff is not None else "vcdiff", "--version",
            args.require_live or args.open_vcdiff is not None,
        ),
    }
    if args.candidate is not None:
        candidate = shutil.which(args.candidate)
        if candidate is None:
            raise ValueError(f"Candidate executable not found: {args.candidate}")
        references["candidate"] = {"path": candidate, "checked": 0, "passed": 0}

    passed = mismatches = permissive_checks = 0
    crashes = timeouts = 0
    for case, source, patch in read_cases(path, profile=args.profile):
        name, expected = case["id"], case["expected"]
        errors = []
        actual = python_result(source, patch, profile=args.profile)
        if actual != expected:
            errors.append(f"Python returned {str(actual)[:160]}, expected {str(expected)[:160]}")
        if expected == {"err": "CrossSegmentCopy"}:
            permissive_checks += 1
            alternate = python_result(source, patch, permissive=True, profile=args.profile)
            if "ok" not in alternate or alternate != case.get("open_vcdiff"):
                errors.append(f"permissive Python returned {alternate!r}, expected {case.get('open_vcdiff')!r}")

        for tool, info in references.items():
            if info is None:
                continue
            # A candidate always implements the strict profile.
            want = expected if tool == "candidate" else case.get(tool, expected)
            info["checked"] += 1
            try:
                check_external(tool, info["path"], source, patch, want)
                info["passed"] += 1
            except subprocess.TimeoutExpired:
                timeouts += 1
                errors.append(f"{tool}: timeout after {TIMEOUT}s")
            except DecoderCrash as exc:
                crashes += 1
                errors.append(f"{tool}: {exc}")
            except (ValueError, OSError) as exc:
                errors.append(f"{tool}: {exc}")
        if errors:
            print(f"{name}: " + "; ".join(errors), file=sys.stderr)
            mismatches += 1
        else:
            passed += 1

    report = {
        "profile": args.profile,
        "corpus": str(path), "cases": passed + mismatches, "passed": passed,
        "crashes": crashes, "timeouts": timeouts,
        "mismatches": mismatches, "permissive_python_checks": permissive_checks,
        "xdelta3_installed": references["xdelta3"] is not None, "references": references,
    }
    if args.profile == "v02" and path.resolve() == BUNDLED:
        report["extension_corpus"] = str(EXTENSIONS)
    if args.selftest:
        report["selftest"] = "failed" if mismatches else "passed"
    print(json.dumps(report, indent=2))
    return int(mismatches != 0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    selection = ap.add_mutually_exclusive_group(required=True)
    selection.add_argument("--selftest", action="store_true", help="run the bundled RFC corpus")
    selection.add_argument("--corpus", type=Path, help="JSON fixture file or directory")
    ap.add_argument("--profile", choices=("v01", "v02"), default="v01",
                    help="v01 (default) or v02 with application headers and xdelta3 Adler-32")
    ap.add_argument("--candidate", help="strict decoder accepting SOURCE PATCH OUTPUT")
    ap.add_argument("--xdelta3", metavar="PATH", help="require this xdelta3 executable")
    ap.add_argument("--open-vcdiff", metavar="PATH", help="require this Google vcdiff executable")
    ap.add_argument("--require-xdelta3", action="store_true", help="fail if xdelta3 is missing")
    ap.add_argument("--require-live", action="store_true", help="require both reference tools")
    try:
        return run_corpus(ap.parse_args())
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
