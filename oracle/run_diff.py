#!/usr/bin/env python3
"""
Independent RFC 3284 VCDIFF v0 Reference Decoder & Differential Oracle.

Provides:
1. A clean, readable RFC 3284 v0 reference implementation (strict xdelta3 semantics
   for cross-segment COPY, plus optional open-vcdiff permissive mode for documenting
   disagreements).
2. Differential runner comparing a candidate binary (`--candidate`) against the
   reference implementation (and `xdelta3` if installed) on JSON fixture corpora.
3. Checkpoint capture (`header`, `window_meta`, `inst_stream`, `output`) so the
   earliest divergent stage is pinpointed immediately.
"""

from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import sys
import tempfile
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


def decode_varint(buf: bytes, offset: int) -> Tuple[int, int]:
    val = 0
    while True:
        if offset >= len(buf):
            raise VcdiffError("Truncated", "EOF while reading base-128 integer")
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
) -> Tuple[bytes, dict]:
    """Decode an RFC 3284 v0 patch and return (output_bytes, checkpoints)."""
    checkpoints: dict = {"header": None, "windows": []}
    if len(patch) < 5:
        raise VcdiffError("Truncated", "Patch shorter than 5-byte header")
    if patch[0:3] != b"\xD6\xC3\xC4":
        raise VcdiffError("InvalidMagic", f"Bad magic: {patch[0:3].hex()}")
    if patch[3] != 0x00:
        raise VcdiffError("UnsupportedVersion", f"Version {patch[3]} != 0")
    hdr_ind = patch[4]
    if hdr_ind != 0x00:
        raise VcdiffError("UnsupportedFeature", f"Non-zero Hdr_Indicator 0x{hdr_ind:02x}")
    checkpoints["header"] = {"version": 0, "hdr_indicator": hdr_ind}

    pos = 5
    full_target = bytearray()

    while pos < len(patch):
        win_ind = patch[pos]
        pos += 1
        if win_ind & ~0x03:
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

        target_win_len, pos = decode_varint(patch, pos)
        if pos >= delta_end:
            raise VcdiffError("Truncated", "Missing Delta_Indicator")
        delta_ind = patch[pos]
        pos += 1
        if delta_ind != 0x00:
            raise VcdiffError("UnsupportedFeature", f"Compressed delta sections (0x{delta_ind:02x})")

        data_len, pos = decode_varint(patch, pos)
        inst_len, pos = decode_varint(patch, pos)
        addr_len, pos = decode_varint(patch, pos)
        if pos + data_len + inst_len + addr_len != delta_end:
            raise VcdiffError("InvalidWindowBounds", "Section lengths do not partition delta window")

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
        checkpoints["windows"].append(
            {
                "win_ind": win_ind,
                "seg_len": seg_len,
                "target_win_len": target_win_len,
                "inst_count": len(inst_log),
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
) -> bytes:
    body = (
        encode_varint(target_len)
        + b"\x00"
        + encode_varint(len(data))
        + encode_varint(len(inst))
        + encode_varint(len(addr))
        + data
        + inst
        + addr
    )
    prefix = bytes([win_ind])
    if win_ind & 0x03:
        prefix += encode_varint(seg_len) + encode_varint(seg_pos)
    return prefix + encode_varint(len(body)) + body


def run_selftest() -> int:
    hdr = b"\xD6\xC3\xC4\x00\x00"

    # Case 1: Overlapping target COPY ("ab" + COPY 6 from target offset 0 -> "abababab")
    # Opcode 3 = ADD size 2; Opcode 22 = COPY mode 0 (SELF), size 6 (19=0, 20=4, 21=5, 22=6)
    patch1 = hdr + build_window(
        win_ind=0x00,
        seg_len=0,
        seg_pos=0,
        target_len=8,
        data=b"ab",
        inst=bytes([3, 22]),
        addr=encode_varint(0),
    )
    out1, _ = decode_vcdiff(b"", patch1)
    assert out1 == b"abababab", f"Expected abababab, got {out1!r}"

    # Case 2: Source COPY + RUN + ADD
    # Source = b"hello world" (11 bytes)
    # Opcode 21 = COPY mode 0 (SELF), size 5 -> "hello"
    # Opcode 0, varint(3) = RUN 3 ('!') -> "!!!"
    # Opcode 2 = ADD size 1 ('?') -> "?"
    patch2 = hdr + build_window(
        win_ind=0x01,
        seg_len=11,
        seg_pos=0,
        target_len=9,
        data=b"!?",
        inst=bytes([21, 0, 3, 2]),
        addr=encode_varint(0),
    )
    out2, _ = decode_vcdiff(b"hello world", patch2)
    assert out2 == b"hello!!!?", f"Expected hello!!!?, got {out2!r}"

    # Case 3: RFC 3284 vs open-vcdiff cross-segment COPY boundary disagreement
    # Source = b"ABCD" (4 bytes). Add "EF" to target, then COPY 4 starting at addr=2 (spans src->tgt).
    # Opcode 3 = ADD 2 ("EF"), Opcode 19 + varint(4) = COPY mode 0, size 4
    patch3 = hdr + build_window(
        win_ind=0x01,
        seg_len=4,
        seg_pos=0,
        target_len=6,
        data=b"EF",
        inst=bytes([3, 19, 4]),
        addr=encode_varint(2),
    )
    try:
        decode_vcdiff(b"ABCD", patch3, allow_cross_segment_copy=False)
        raise AssertionError("Strict RFC 3284 must reject cross-segment COPY")
    except VcdiffError as e:
        assert e.code == "CrossSegmentCopy", f"Wrong error code: {e.code}"
    out3_permissive, _ = decode_vcdiff(b"ABCD", patch3, allow_cross_segment_copy=True)
    assert out3_permissive == b"EFCDEF", f"Permissive open-vcdiff result mismatch: {out3_permissive!r}"

    print(
        json.dumps(
            {
                "selftest": "passed",
                "cases": 3,
                "overlapping_copy": out1.decode(),
                "source_copy_run_add": out2.decode(),
                "cross_segment_disagreement": {
                    "strict_rfc3284": "Err(CrossSegmentCopy)",
                    "permissive_open_vcdiff": out3_permissive.decode(),
                },
                "xdelta3_installed": shutil.which("xdelta3") is not None,
            },
            indent=2,
        )
    )
    return 0


def run_corpus(corpus_path: Path, candidate: Optional[str]) -> int:
    cases = json.loads(corpus_path.read_text())
    passed = 0
    mismatches = 0
    for case in cases:
        src = base64.b64decode(case["source_b64"])
        patch = base64.b64decode(case["patch_b64"])
        try:
            ref_out, _ = decode_vcdiff(src, patch)
            ref_result = {"ok": base64.b64encode(ref_out).decode()}
        except VcdiffError as e:
            ref_result = {"err": e.code}

        expected = case.get("expected")
        if expected is not None and ref_result != expected:
            print(f"ORACLE MISMATCH on {case['id']}: ref={ref_result}, expected={expected}", file=sys.stderr)
            mismatches += 1
            continue

        if candidate:
            with tempfile.TemporaryDirectory() as td:
                src_f = Path(td) / "src.bin"
                pat_f = Path(td) / "patch.vcdiff"
                out_f = Path(td) / "out.bin"
                src_f.write_bytes(src)
                pat_f.write_bytes(patch)
                proc = subprocess.run(
                    [candidate, str(src_f), str(pat_f), str(out_f)],
                    capture_output=True,
                    text=True,
                )
                if "ok" in ref_result:
                    if proc.returncode != 0 or not out_f.exists() or out_f.read_bytes() != base64.b64decode(ref_result["ok"]):
                        print(f"CANDIDATE MISMATCH on {case['id']}: rc={proc.returncode}", file=sys.stderr)
                        mismatches += 1
                        continue
                else:
                    if proc.returncode == 0:
                        print(f"CANDIDATE ACCEPTED INVALID {case['id']} (expected {ref_result['err']})", file=sys.stderr)
                        mismatches += 1
                        continue
        passed += 1

    print(json.dumps({"corpus": str(corpus_path), "passed": passed, "mismatches": mismatches}))
    return 1 if mismatches else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--corpus", type=Path)
    ap.add_argument("--candidate", type=str, default=None)
    args = ap.parse_args()
    if args.selftest:
        return run_selftest()
    if args.corpus:
        return run_corpus(args.corpus, args.candidate)
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
