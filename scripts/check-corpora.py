#!/usr/bin/env python3
"""Rebuild public files from real release pairs and controlled edits. Run serially."""
import argparse
import bz2
import csv
import gzip
import hashlib
import lzma
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
XD = BUILD / "references/xdelta3"
GOOGLE = BUILD / "references/vcdiff"
MIB = 1 << 20
BUILDS = ("scalar", "avx2", "avx512")
# Use the decompressed tar stream, including headers and padding, as a single file.
PAIRS = {
    "curl": ("curl-7.85.0.tar.xz", "curl-7.86.0.tar.xz"),
    "ffmpeg": ("ffmpeg-4.4.3.tar.xz", "ffmpeg-5.1.2.tar.xz"),
    "postgresql": ("postgresql-14.6.tar.bz2", "postgresql-15.1.tar.bz2"),
    "go": ("go1.19.2.linux-amd64.tar.gz", "go1.19.3.linux-amd64.tar.gz"),
    "tensorflow": ("v2.8.4", "v2.10.1"),
    "gcc": ("gcc-11.3.0.tar.xz", "gcc-12.2.0.tar.xz"),
    "linux5": ("linux-5.15.80.tar.xz", "linux-5.19.9.tar.xz"),
    "linux6": ("linux-6.12.1.tar.xz", "linux-6.12.2.tar.xz"),
}
GROUPS = ("zlib", "silesia", "coreutils", "kernel", "enwik9", *PAIRS)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def obtain(args, name):
    with Path(__file__).with_name("corpora.csv").open() as f:
        row, = (entry for entry in csv.DictReader(f) if entry["file"] == name)
    path = args.cache / name

    def check(file):
        if file.stat().st_size != int(row["bytes"]) or digest(file) != row["sha256"]:
            raise ValueError(f"wrong size or digest for {name}")

    if not path.exists() and args.fetch:
        with tempfile.TemporaryDirectory(dir=args.cache) as tmp:
            partial = Path(tmp) / "download"
            subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https", "--retry", "2",
                            "--max-time", "600", "--max-filesize", row["bytes"],
                            "-o", partial, row["url"]], check=True)
            check(partial)
            partial.rename(path)
    else:
        check(path)
    return path


def unpack(archive, path):
    opener = {".xz": lzma.open, ".bz2": bz2.open}.get(archive.suffix, gzip.open)
    with opener(archive, "rb") as src, path.open("wb") as out:
        shutil.copyfileobj(src, out, MIB)


def files(args, group, src, target):
    if group in PAIRS:
        for path, name in zip((src, target), PAIRS[group]):
            unpack(obtain(args, name), path)
        yield group
    elif group == "zlib":
        with tarfile.open(obtain(args, "corpora.tgz"), "r|gz") as archive:
            count = 0
            for member in archive:
                if not member.isfile() or member.name.endswith("/README.md"):
                    continue
                # The archive supplies bytes and a label, never an output path.
                with archive.extractfile(member) as stream, target.open("wb") as out:
                    shutil.copyfileobj(stream, out, MIB)
                count += 1
                yield member.name.split("/", 1)[1]
            if count != 58:
                raise ValueError(f"unexpected zlib-ng file count: {count}")
    elif group in ("silesia", "enwik9"):
        with zipfile.ZipFile(obtain(args, group + ".zip")) as archive:
            names = sorted(m.filename for m in archive.infolist() if not m.is_dir())
            if len(names) != (12 if group == "silesia" else 1):
                raise ValueError("unexpected ZIP layout")
            for name in names:
                with archive.open(name) as stream, target.open("wb") as out:
                    shutil.copyfileobj(stream, out, MIB)
                yield name
    else:
        unpack(obtain(args, group + ".gz"), target)
        yield group


def change_source(target, source):
    # Keep the published target intact. Rotate alternating blocks and change
    # one byte per block, including short tails and the one-byte test.
    with target.open("rb") as inp, source.open("wb") as out:
        k = 0
        while block := inp.read(65536):
            if k % 2:
                block = block[509:] + block[:509]
            i = (k * 97) % len(block)
            out.write(block[:i] + bytes([block[i] ^ 0xa5]) + block[i+1:])
            k += 1


def run(*cmd):
    subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL, timeout=600)


def encode(method, source, target, patch, release):
    patch.unlink(missing_ok=True)
    src = source
    if method == "google":
        # Keep the complete curl dictionary. Bound memory for large corpora.
        if not release and source.stat().st_size > 8 * MIB:
            src = source.with_name("prefix")
            with source.open("rb") as f:
                src.write_bytes(f.read(8 * MIB))
        run(GOOGLE, "encode", "--target_matches", f"--dictionary={src}",
            f"--target={target}", f"--delta={patch}")
    else:
        opts = ["-s", src] if method != "no-source" else []
        if not opts:
            src = source.with_name("empty")
            src.write_bytes(b"")
        run(XD, "-e", "-D", "-S", "none", "-A", "-n", *opts, target, patch)
    return src


def check(group, name, directory, rows, keep_pairs, bin_dir):
    source, target, patch, out = [directory / n for n in ("source", "target", "patch", "output")]
    methods = ["xdelta3"]
    if group not in PAIRS:
        change_source(target, source)
        methods.append("google")
        if target.stat().st_size <= 64 * MIB:
            methods.append("no-source")
    elif group == "curl":
        methods.append("google")
    size = target.stat().st_size
    expected = digest(target)
    for method in methods:
        src = encode(method, source, target, patch, group in PAIRS)
        # Compare every decoder directly to the unmodified target. The pinned
        # encoder's own decode also checks the fixture and the chosen flags.
        if method == "google":
            run(GOOGLE, "decode", f"--max_target_file_size={size}", f"--dictionary={src}",
                f"--target={out}", f"--delta={patch}")
        else:
            run(XD, "-d", "-q", "-D", "-R", "-s", src, patch, out)
        run("cmp", "--", target, out)
        out.unlink()
        for variant in BUILDS:
            run(bin_dir / variant, src, patch, out, str(size))
            run("cmp", "--", target, out)
            out.unlink()
        rows.writerow([group, name, method, src.stat().st_size, patch.stat().st_size, size,
                       digest(src), digest(patch), expected, *["pass"] * len(BUILDS)])
        if keep_pairs and group in PAIRS and method == "xdelta3":
            dest = keep_pairs / group
            dest.mkdir()
            for file in (src, target, patch):
                shutil.copyfile(file, dest / file.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, default=BUILD / "verified")
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--work-dir", type=Path, help="scratch directory, default is --cache")
    parser.add_argument("--fetch", action="store_true", help="download missing pinned archives")
    parser.add_argument("--groups", nargs="+", choices=GROUPS, default=GROUPS)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--keep-pairs", type=Path,
                        help="new directory to retain verified xdelta3 release pairs for timing")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    if args.keep_pairs:
        args.keep_pairs.mkdir()
    os.environ.pop("XDELTA", None)
    os.environ["LC_ALL"] = "C"
    with tempfile.TemporaryDirectory(dir=args.work_dir or args.cache) as work:
        directory = Path(work)
        with (directory / "results").open("x", newline="") as f:
            rows = csv.writer(f, lineterminator="\n")
            rows.writerow(["group", "input", "encoder", "source_bytes", "patch_bytes",
                           "target_bytes", "source_sha256", "patch_sha256", "target_sha256", *BUILDS])
            for group in args.groups:
                for name in files(args, group, directory / "source", directory / "target"):
                    print(group, name, flush=True)
                    check(group, name, directory, rows, args.keep_pairs, args.bin_dir)
                    f.flush()
        with args.output.open("xb") as out, (directory / "results").open("rb") as source:
            shutil.copyfileobj(source, out)


if __name__ == "__main__":
    main()
