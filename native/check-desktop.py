#!/usr/bin/env python3
"""Repeat the desktop tests using the unpacked program without Cargo or Rattle."""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
KEEP = b"existing destination\0\xff"


def command(exe, source, patch, output, limit, *, result=0, diagnostic=b""):
    # The patch is always in the private test folder, even if the source
    # or destination is a device. Keep staging files here for the leak check.
    tmp = str(patch.parent.resolve())
    env = dict(os.environ, TMPDIR=tmp, TMP=tmp, TEMP=tmp)
    run = subprocess.run([exe, source, patch, output, limit], env=env, capture_output=True, timeout=30)
    if (run.returncode, run.stdout, run.stderr) != (result, b"", diagnostic):
        raise SystemExit(f"Unexpected result: {run!r}")


def check(exe, kit, work):
    old, patch, out = (work / name for name in ("old file.bin", "変更.vcdiff", "new file.bin"))
    with zipfile.ZipFile(kit) as bundle:
        source = bundle.read("old.bin")
        answer = bundle.read("expected.bin")
        if hashlib.sha256(answer).hexdigest() != "f6ab2b34c05fed1b5911ab3bc8d7205e62f773d89829e4d12333ff59bfd322d4":
            raise SystemExit("Unexpected answer in the threshold kit")
        old.write_bytes(source)
        for n in (32767, 32768):
            data = bundle.read(f"{n}.vcdiff")
            if len(data) != n:
                raise SystemExit(f"Wrong patch length for {n}")
            patch.write_bytes(data)
            out.write_bytes(KEEP)
            command(exe, old, patch, out, str(len(answer)))
            if out.read_bytes() != answer:
                raise SystemExit(f"Output mismatch for {n}")
            for suffix, limit, error in ((b"", len(answer) - 1, b"OutputTooSmall"),
                                         (b"\x03", len(answer), b"InvalidWindowBounds")):
                patch.write_bytes(data + suffix)
                sentinel = KEEP + error
                out.write_bytes(sentinel)
                command(exe, old, patch, out, str(limit), result=1, diagnostic=b"ERR:" + error + b"\n")
                if out.read_bytes() != sentinel:
                    raise SystemExit(f"Rejection overwrote the output for {n}")
    if old.read_bytes() != source:
        raise SystemExit("The source changed")
    print("Passed six checks at the 32 KiB boundary.")

    # A short direct write and an earlier-target COPY that requires disk
    # readback. Use the OS null device as the input and as the output.
    large = runpy.run_path(str(HERE / "check-offsets.py"))
    old.write_bytes(b"")
    for history in (False, True):
        length = (8 << 20) + 431 if history else 3 << 20
        delta = large["HEADER"] + large["tile"](b"patch\0\xff", length)
        expected = "b839f347913ed7ff49fd7f6c16b4917234275c8c5ec09442f991585fe8bf3adc"
        if history:
            delta += large["read_window"](2, 0, 8 << 20, [(0, 4 << 20)])
            expected = "7fac371e68641f20db89a7a6a6a0896b8de9cbee0359561b26d5468f700e7a70"
            length += 4 << 20
        patch.write_bytes(delta)
        command(exe, os.devnull, patch, out, str(length))
        if out.stat().st_size != length or large["hashed"](out) != expected:
            raise SystemExit(f"Incorrect result for empty input, length {length}")
        command(exe, old, patch, os.devnull, str(length))
        command(exe, old, patch, os.devnull, str(length - 1), result=1,
                diagnostic=b"ERR:OutputTooSmall\n")
    print("Passed six null device checks.")
    if any(work.glob(".rattle-vcdiff-*.tmp")):
        raise SystemExit("Found a leaked temporary file")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path)
    parser.add_argument("--kit", type=Path, default=HERE.parent / "threshold.zip")
    parser.add_argument("--full", action="store_true", help="also write and verify a 5 GiB file")
    parser.add_argument("--work-dir", type=Path)
    args = parser.parse_args()
    exe = args.program.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="VCDIFF Δ ", dir=args.work_dir) as tmp:
        check(exe, args.kit, Path(tmp))
        if args.full:
            runpy.run_path(str(HERE / "check-offsets.py"))["check"](exe, Path(tmp))
