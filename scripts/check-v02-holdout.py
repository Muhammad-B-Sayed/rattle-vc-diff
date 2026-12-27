#!/usr/bin/env python3
"""Check independent release updates with pinned xdelta3, optionally a frozen v0.2 CLI.

    python3 -B scripts/check-v02-holdout.py --fetch --selftest
    python3 -B scripts/check-v02-holdout.py --candidate PATH --sha256 HASH

Offline by default. Only the six original downloads are cached. Output is JSON.
"""
import argparse
from collections import Counter
import hashlib
import json
import lzma
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import decode_varint, tool_env

XD = ROOT / "build/references/xdelta3"
XD_SHA = "f71b963adb45698459e4505735696464e406d7468af315c2b56358535ae8c465"
# SHA-256 of the 18 concatenated binary patch digests, in generation order.
SUITE_SHA = "af8a911e45558d36bca360099532f5495cae7e430bd9746d644b6dd3e7b05d49"
# Archive byte length and SHA-256, before any decompression.
PAIRS = {
    "sqlite": ("https://www.sqlite.org/2024/", [
        ("sqlite-amalgamation-3460000.zip", 2763740,
         "712a7d09d2a22652fb06a49af516e051979a3984adb067da86760e60ed51a7f5"),
        ("sqlite-amalgamation-3460100.zip", 2764032,
         "77823cb110929c2bcb0f5d48e4833b5c59a8a6e40cdea3936b99e199dbbe5784"),
    ]),
    "gzip": ("https://ftp.gnu.org/gnu/gzip/", [
        ("gzip-1.12.tar.xz", 825548,
         "ce5e03e519f637e1f814011ace35c4f87b33c0bbabeec35baf5fbd3479e91956"),
        ("gzip-1.13.tar.xz", 838248,
         "7454eb6935db17c6655576c2e1b0fabefd38b4d0936e0f87f48cd062ce91a057"),
    ]),
    "curl": ("https://curl.se/download/", [
        ("curl-8.12.1.tar.xz", 2768160,
         "0341f1ed97a26c811abaebd37d62b833956792b7607ea3f15d001613c76de202"),
        ("curl-8.13.0.tar.xz", 2773628,
         "4a093979a3c2d02de2fbc00549a32771007f2e78032c6faa5ecd2f7a9e152025"),
    ]),
}
KEEP = b"existing destination\x00\xff"
CHUNK = 524288


def require(ok, message):
    if not ok:
        sys.exit(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def obtain(args, url, archive):
    name, size, expected = archive
    path = args.cache / name

    def verify(file):
        require(file.stat().st_size == size and digest(file) == expected, f"Wrong size or SHA-256: {name}")

    if not path.exists():
        require(args.fetch, f"Missing {path}. Run --fetch --selftest first.")
        with tempfile.TemporaryDirectory(dir=args.cache) as tmp:
            partial = Path(tmp) / name
            subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https", "--max-time", "60",
                            "--max-filesize", str(size), "-o", partial, url + name], check=True)
            verify(partial)
            partial.rename(path)
    verify(path)
    return path


def unpack(project, archive, dest):
    # Read one ordinary file, one complete tar stream, and one raw compressed archive.
    with dest.open("xb") as out:
        if project == "sqlite":
            with zipfile.ZipFile(archive) as z, z.open(archive.stem + "/sqlite3.c") as src:
                shutil.copyfileobj(src, out)
        elif project == "gzip":
            with lzma.open(archive) as src:
                shutil.copyfileobj(src, out)
        else:
            with archive.open("rb") as src:
                shutil.copyfileobj(src, out)


def windows(wire, target, checked):
    """Validate encoder framing and per-window sums against the public target."""
    header = b"\xd6\xc3\xc4\0" + (b"\x04\x0ftarget//source/" if checked else b"\0")
    require(wire.startswith(header), "Unexpected xdelta3 application metadata")
    pos = len(header)
    parts = []
    with target.open("rb") as f:
        while pos < len(wire):
            start, flag = pos, wire[pos]
            pos += 1
            require(flag in (0, 1, 4, 5) and bool(flag & 4) == checked, "Unexpected window flags")
            if flag & 1:
                _, pos = decode_varint(wire, pos)
                _, pos = decode_varint(wire, pos)
            length, pos = decode_varint(wire, pos)
            end = pos + length
            require(end <= len(wire), "Truncated delta")
            size, pos = decode_varint(wire, pos, end)
            require(pos < end and wire[pos] == 0 and 0 < size <= 10_000_000, "Invalid delta header")
            pos += 1
            payload = 0
            for _ in range(3):
                count, pos = decode_varint(wire, pos, end)
                payload += count
            require(pos + 4 * checked + payload == end, "Incorrect section partition")
            if checked:
                adler = 1
                remaining = size
                while remaining:
                    block = f.read(min(remaining, CHUNK))
                    require(block, "Window exceeds target")
                    adler = zlib.adler32(block, adler)
                    remaining -= len(block)
                require(wire[pos:pos + 4] == adler.to_bytes(4, "big"), "Wrong encoded checksum")
            else:
                f.seek(size, 1)
            parts.append((start, end, size, pos))
            pos = end
        require(parts and f.tell() == target.stat().st_size, "Window sizes disagree with target")
    return parts


def command(folder, *argv):
    return subprocess.run(argv, cwd=folder, env=tool_env(), stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=60)


def patches(project, folder):
    parts = {}
    for name, options in [
        ("default", []), ("checked", ["-W", str(CHUNK)]),
        ("plain", ["-W", str(CHUNK), "-A", "-n"]),
    ]:
        raw = ["-D"] if project == "curl" else []
        p = command(folder, XD, "-e", "-S", "none", *raw, *options, "-s", "source", "target", name)
        require(p.returncode == 0, f"{project}/{name}: encode failed {p.stderr[:200]!r}")
        wire = (folder / name).read_bytes()
        parts[name] = windows(wire, folder / "target", name != "plain")
        yield name, len(parts[name]), False

    # Whole independent windows have identical target boundaries. Always finish
    # on a checked window so one byte short must mask the late checksum error.
    checked, plain = parts["checked"], parts["plain"]
    require(len(checked) >= 3 and [w[2] for w in checked] == [w[2] for w in plain],
            "Need multiple matching windows")
    wires = {k: memoryview((folder / k).read_bytes()) for k in ("plain", "checked")}
    with (folder / "mixed").open("xb") as out:
        out.write(wires["checked"][:checked[0][0]])
        for index in range(len(checked)):
            kind = "checked" if (len(checked) - 1 - index) % 2 == 0 else "plain"
            start, end, _, checksum = parts[kind][index]
            last_checksum = out.tell() + checksum - start
            out.write(wires[kind][start:end])
    yield "mixed", len(checked), False
    for kind, offset in [("checked", checked[-1][3]), ("mixed", last_checksum)]:
        name = kind + "-bad"
        damaged = folder / name
        shutil.copyfile(folder / kind, damaged)
        with damaged.open("r+b") as f:
            f.seek(offset)
            byte = f.read(1)[0]
            f.seek(offset)
            f.write(bytes([byte ^ 1]))
        yield name, len(checked), True


def reference(folder, name, bad, target_hash, label):
    out = folder / "reference"
    out.unlink(missing_ok=True)
    p = command(folder, XD, "-d", "-D", "-R", "-s", "source", name, out.name)
    if bad:
        ok = p.returncode == 1 and b"target window checksum mismatch" in p.stderr
    else:
        ok = p.returncode == 0 and out.is_file() and digest(out) == target_hash
    require(ok, f"{label}: xdelta3 exit {p.returncode}, stderr={p.stderr[:250]!r}")


def candidate_checks(exe, folder, name, bad, target_hash, label, counts):
    out = folder / "output"
    size = (folder / "target").stat().st_size
    for cap in (None, size, size - 1):
        error = "OutputTooSmall" if cap == size - 1 else "ChecksumMismatch" if bad else None
        diagnostic = f"ERR:{error}\n".encode() if error else b""
        for existing in (False, True):
            out.unlink(missing_ok=True)
            if existing:
                out.write_bytes(KEEP)
                before = out.stat()
            args = [] if cap is None else [str(cap)]
            info = f"{label} capacity={cap} existing={existing}"
            p = command(folder, exe, "source", name, out.name, *args)
            require((p.returncode, p.stdout, p.stderr) == (int(bool(error)), b"", diagnostic),
                    f"{info}: expected {error or 'success'}, got {p.returncode} "
                    f"stdout={p.stdout[:100]!r} stderr={p.stderr[:200]!r}")
            if not error:
                require(out.is_file() and digest(out) == target_hash, f"{info}: wrong target")
            elif existing:
                require(out.is_file() and os.path.samestat(before, out.stat()) and
                        out.stat().st_size == len(KEEP) and out.read_bytes() == KEEP,
                        f"{info}: existing output changed")
            else:
                require(not os.path.lexists(out), f"{info}: failed decode left an output")
            counts[error or "ok"] += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache", type=Path, default=ROOT / "build/v02/holdout-v02")
    parser.add_argument("--fetch", action="store_true", help="download missing archives during setup")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--selftest", action="store_true", help="prepare and check references only")
    mode.add_argument("--candidate", type=Path, help="test one frozen CLI offline")
    parser.add_argument("--sha256", help="expected frozen CLI digest")
    args = parser.parse_args()
    if (args.fetch and args.candidate) or (args.sha256 and args.selftest):
        parser.error("--fetch needs --selftest and --sha256 needs --candidate")
    require(digest(XD) == XD_SHA, f"Expected the pinned xdelta3 at {XD}")
    args.cache.mkdir(parents=True, exist_ok=True)
    report = {"xdelta3_sha256": XD_SHA, "patches": [], "candidate_checks": Counter()}
    if args.candidate:
        exe = args.candidate.resolve()
        report["candidate_sha256"] = digest(exe)
        require(not args.sha256 or args.sha256 == report["candidate_sha256"], "Wrong candidate hash")
    for project, (url, archives) in PAIRS.items():
        with tempfile.TemporaryDirectory(dir=args.cache) as tmp:
            folder = Path(tmp)
            for dest, archive in zip(("source", "target"), archives, strict=True):
                unpack(project, obtain(args, url, archive), folder / dest)
            source_hash = digest(folder / "source")
            target_hash = digest(folder / "target")
            for name, n, bad in patches(project, folder):
                label = f"{project}/{name}"
                patch_hash = digest(folder / name)
                reference(folder, name, bad, target_hash, label)
                if args.candidate:
                    candidate_checks(exe, folder, name, bad, target_hash, label, report["candidate_checks"])
                    require(digest(folder / name) == patch_hash and digest(folder / "source") == source_hash,
                            f"{label}: modified input")
                report["patches"].append(dict(case=label, windows=n, source_sha256=source_hash,
                                              patch_sha256=patch_hash, target_sha256=target_hash,
                                              expected="ChecksumMismatch" if bad else "ok"))
    require(len(report["patches"]) == 18, "Incomplete holdout")
    hashes = b"".join(bytes.fromhex(row["patch_sha256"]) for row in report["patches"])
    report["suite_sha256"] = hashlib.sha256(hashes).hexdigest()
    require(report["suite_sha256"] == SUITE_SHA, "Holdout patches changed")
    if args.candidate:
        require(digest(exe) == report["candidate_sha256"], "Candidate changed")
        require(report["candidate_checks"] == {"ok": 48, "OutputTooSmall": 36, "ChecksumMismatch": 24},
                "Incomplete candidate run")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
