#!/usr/bin/env python3
"""Prepare missing inputs and checksum variants outside the measurement loop."""
import argparse
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from matrix.common import AXES, ROOT, commands, digest, inventory, require
import race
from compare import varint


def integer(f):
    n = 0
    while True:
        byte = f.read(1)
        require(byte, "truncated patch")
        n = n * 128 + (byte[0] & 127)
        require(n <= 0xffffffff, "integer overflow")
        if byte[0] < 128:
            return n


def copy_bytes(src, emit, n):
    while n:
        chunk = src.read(min(n, 1 << 20))
        require(chunk, "short section")
        emit(chunk)
        n -= len(chunk)


def checked_patch(folder, emit):
    """Keep every existing instruction, address and literal. Add only checksums."""
    with (folder / "patch").open("rb") as patch, (folder / "target").open("rb") as target:
        header = patch.read(5)
        require(header == bytes.fromhex("d6 c3 c4 00 00"), "unexpected plain header")
        emit(header)
        while flag := patch.read(1):
            require(flag[0] < 3, "unexpected plain window")
            emit(bytes([flag[0] | 4]))
            if flag[0]:
                emit(varint(integer(patch)) + varint(integer(patch)))
            length = integer(patch)
            start = patch.tell()
            size = integer(patch)
            require(patch.read(1) == b"\0", "compressed window")
            payload = sum(integer(patch) for _ in range(3))
            head = patch.tell() - start
            require(head + payload == length, "bad section lengths")
            adler = 1
            while size:
                chunk = target.read(min(size, 1 << 20))
                require(chunk, "target too short")
                adler = zlib.adler32(chunk, adler)
                size -= len(chunk)
            emit(varint(length + 4))
            patch.seek(start)
            copy_bytes(patch, emit, head)
            emit(adler.to_bytes(4, "big"))
            copy_bytes(patch, emit, payload)
        require(not target.read(1), "target too long")


def prepare(args, case, expected, encoder):
    folder = args.root / case
    folder.parent.mkdir(exist_ok=True, parents=True)
    if not folder.exists():
        suite, name = case.split("/")
        with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
            work = Path(tmp)
            src, patch, target = (work / k for k in ("source", "patch", "target"))
            if suite == "inputs":
                target.write_bytes(race.fixture(name, src, patch, args.comparison / "archives"))
                (work / "edited").unlink(missing_ok=True)
            else:
                corpus = runpy.run_path(str(ROOT / "scripts/check-corpora.py"))
                args.cache = args.root / "downloads"
                args.cache.mkdir(exist_ok=True)
                list(corpus["files"](args, name, src, target))
                subprocess.run([encoder, "-e", "-D", "-S", "none", "-A", "-n", "-s",
                                src, target, patch], check=True, timeout=600)
            validate(work, expected)
            work.rename(folder)
    validate(folder, expected)
    for fmt in args.formats:
        if fmt == "plain":
            continue
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            new = Path(tmp) / fmt
            if fmt == "checked":
                with new.open("xb") as out:
                    checked_patch(folder, out.write)
            else:
                # Relative paths keep the application header identical across hosts.
                subprocess.run([encoder, "-e", "-D", "-S", "none", "-s", "source", "target", new],
                               cwd=folder, check=True, timeout=600)
            if (folder / fmt).exists():
                require(digest(folder / fmt) == digest(new), f"{case}/{fmt} changed")
            else:
                new.rename(folder / fmt)
    print(case, "ready", flush=True)


def validate(folder, expected):
    for name in ("source", "target", "patch"):
        require(digest(folder / name) == expected[name + "_sha256"], f"unexpected {folder}/{name}")


if __name__ == "__main__":
    cases = inventory()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "build/v02")
    parser.add_argument("--comparison", type=Path, required=True)
    parser.add_argument("--cases", nargs="+", choices=cases, default=list(cases))
    parser.add_argument("--formats", nargs="+", choices=AXES["formats"], default=AXES["formats"])
    parser.add_argument("--fetch", action="store_true", help="download missing release archives")
    args = parser.parse_args()
    args.root = args.root.resolve()
    os.environ.pop("XDELTA", None)
    encoder = ROOT / "build/references/xdelta3"
    sha = next(sha for name, _, _, sha in commands(args.comparison) if name == "xdelta3")
    require(digest(encoder) == sha, "wrong xdelta3 encoder")
    for case in args.cases:
        prepare(args, case, cases[case], encoder)
