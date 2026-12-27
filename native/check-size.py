#!/usr/bin/env python3
"""Repeat the 256 MiB desktop file and 5 GiB output limit tests."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

# ADD seven bytes followed by an overlapping COPY. The large patch has
# two 2.5 GiB windows. All per-window lengths fit within 32 bits.
SMALL = bytes.fromhex("d6c3c400000017818080800000070601706174636800ff0813ffffff7900")
LARGE = bytes.fromhex("d6c3c40000" + "00188a8080800000070701706174636800ff081389ffffff7900" * 2)
EXPECTED = "3f8e985c95ad846a503ee8c6cbc7b84cf317d93ae7643b64a65f89ea4a6f2688"


def check(exe, root):
    old, patch, out = (root / name for name in ("old", "patch", "out"))
    old.write_bytes(b"")
    for data, cap, code in ((SMALL, 256 << 20, 0), (LARGE, (5 << 30) - 1, 1)):
        patch.write_bytes(data)
        proc = subprocess.run([exe, old, patch, out, str(cap)], capture_output=True, timeout=120)
        expected = b"ERR:OutputTooSmall\n" if code else b""
        if (proc.returncode, proc.stdout, proc.stderr) != (code, b"", expected):
            raise SystemExit(f"Unexpected exit or message at limit {cap}: {proc!r}")
        with out.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        if out.stat().st_size != 256 << 20 or digest != EXPECTED:
            raise SystemExit(f"Unexpected output at limit {cap}: {digest}")
    print("256 MiB decoded correctly. The rejected 5 GiB update left the result intact.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path)
    with tempfile.TemporaryDirectory() as tmp:
        check(parser.parse_args().program.resolve(), Path(tmp))
