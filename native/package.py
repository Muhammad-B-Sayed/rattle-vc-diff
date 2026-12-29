#!/usr/bin/env python3
"""Bundle only desktop binaries on the verified hash list. Does not upload anything."""
import argparse
import gzip
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PACKAGE = tomllib.loads((HERE / "Cargo.toml").read_text())["package"]
PRODUCT = PACKAGE["name"]
VERSION = PACKAGE["version"]
MAC = "macos-arm64"
INTEL = "macos-x86_64"
WINDOWS = "windows-x86_64"
NOTICE_HASH = "6ff267b906703be75054cd9148037ad347f3afa78f189108e60bd9933a0e3766"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def readme(platform):
    if platform == WINDOWS:
        system = "Windows x64"
        shell = "PowerShell"
        exe = ".\\" + PRODUCT + ".exe"
        show = "Get-Content hello.txt"
        build = ("This preview has no publisher signature. It includes the Microsoft C runtime.\n"
                 "No separate Rust installation is required.")
    else:
        system = "Mac with Apple silicon" if platform == MAC else "Intel Mac"
        shell = "Terminal"
        exe = "./" + PRODUCT
        show = "cat hello.txt"
        build = ("The Mac build has an ad hoc signature. Apple has not notarized this preview.\n"
                 "No separate Rust installation is required.")
    return f"""Rattle VCDIFF {VERSION} for {system}

This command-line program rebuilds a file using an older copy and a VCDIFF
patch. Open {shell} in this folder to try the included example.

  {exe} example/old.txt example/change.vcdiff hello.txt
  {show}

The result should read "Hello, world!" and match example/expected.txt.

Apply a patch

  {exe} old.bin update.vcdiff new.bin

Start with the exact old file the patch expects. Choose a new output path.
The default limit is 64 MiB. For larger files, add the maximum number of
output bytes as a fourth argument. For example, 1073741824 allows 1 GiB.

The program accepts uncompressed VCDIFF version 0 with the default code
table. It reads application headers and verifies Adler-32 when present.
It rejects custom code tables and secondary compression. Keep the source
and patch unchanged while the decoder runs. Use a stable output path.
A compatible patch can be created with this command.

  xdelta3 -e -D -S none -s old.bin new.bin update.vcdiff

A rejected patch leaves an existing output unchanged. A disk error can leave
a partial file. Always check the result against the publisher's hash before
installing it. A patch cut off between complete windows can still decode.

Exit codes
  0  Finished
  1  Patch rejected or output too large
  2  Incorrect arguments
  3  File error

This preview is a native Rust translation. The mathematical proofs
and speed results for the Linux Rattle decoder do not cover this build.
{build}
""".encode()


def contents(platform, binary, docs):
    executable = PRODUCT + (".exe" if platform == WINDOWS else "")
    files = {executable: binary, "README.txt": readme(platform)}
    files["NOTICE"] = (HERE / "NOTICE").read_bytes()
    for name in ("LICENSE", "SPEC.md"):
        files[name] = (ROOT / name).read_bytes()
    files["example/old.txt"] = b"Hello, "
    files["example/change.vcdiff"] = (bytes.fromhex("d6c3c400000107000f0e00070201")
                                      + b"world!\n" + bytes.fromhex("170800"))
    files["example/expected.txt"] = b"Hello, world!\n"
    notice = (docs / "COPYRIGHT-library.html").read_bytes()
    licenses = sorted((docs / "licenses").glob("*.txt"))
    if digest(notice) != NOTICE_HASH or not {"Apache-2.0.txt", "MIT.txt"} <= {p.name for p in licenses}:
        raise SystemExit("Expected the Rust 1.101.0 standard library notices")
    files["notices/rust/COPYRIGHT-library.html"] = notice
    for path in licenses:
        files["notices/rust/licenses/" + path.name] = path.read_bytes()
    for dep in tomllib.loads((HERE / "Cargo.lock").read_text())["package"]:
        name = dep["name"]
        if name == PRODUCT or (platform == WINDOWS and name == "libc"):
            continue
        path = f"notices/{name}-{dep['version']}.txt"
        files[path] = (HERE / path).read_bytes()
    files["SHA256SUMS"] = "".join(f"{digest(data)}  {name}\n" for name, data in files.items()).encode()
    return files


def bundle(directory, platform, files):
    base = f"{PRODUCT}-{VERSION}-{platform}"
    archive = directory / (base + (".zip" if platform == WINDOWS else ".tar.gz"))
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        path = Path(tmp) / archive.name
        if platform == WINDOWS:
            with zipfile.ZipFile(path, "w") as out:
                for name, data in files.items():
                    item = zipfile.ZipInfo(f"{base}/{name}")
                    item.create_system = 0
                    item.external_attr = 0x20
                    out.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED)
        else:
            with path.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
                with tarfile.open(fileobj=gz, mode="w|") as out:
                    for name, data in files.items():
                        item = tarfile.TarInfo(f"{base}/{name}")
                        item.mode = 0o755 if name == PRODUCT else 0o644
                        item.size = len(data)
                        out.addfile(item, io.BytesIO(data))
        path.replace(archive)
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mac", type=Path, help="tested Apple silicon executable")
    parser.add_argument("--intel", type=Path, help="tested Intel Mac executable")
    parser.add_argument("--windows", type=Path, help="tested Windows x64 executable")
    parser.add_argument("--output", type=Path, default=ROOT / "build/native-preview" / VERSION)
    args = parser.parse_args()
    inputs = {MAC: args.mac, INTEL: args.intel, WINDOWS: args.windows}
    builds = {platform: path.read_bytes() for platform, path in inputs.items() if path}
    if not builds:
        parser.error("Supply --mac, --intel or --windows")
    records = (HERE / "verified.sha256").read_text().splitlines()
    hashes = {label: sha for sha, label in (line.split() for line in records)}
    if len(hashes) != len(records):
        raise SystemExit("Duplicate labels in verified.sha256")
    for platform, data in builds.items():
        if digest(data) != hashes.get(f"{PRODUCT}-{VERSION}-{platform}"):
            raise SystemExit(f"{platform} does not match the tested {VERSION} executable")
    docs = Path(subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip()) / "share/doc/rust"
    args.output.mkdir(parents=True, exist_ok=True)
    for platform, data in builds.items():
        path = bundle(args.output, platform, contents(platform, data, docs))
        checksum = f"{digest(path.read_bytes())}  {path.name}"
        path.with_name(path.name + ".sha256").write_text(checksum + "\n", encoding="ascii")
        print(checksum)


if __name__ == "__main__":
    main()
