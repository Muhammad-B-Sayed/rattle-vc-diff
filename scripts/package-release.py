#!/usr/bin/env python3
"""Package the local Linux candidate only after checking all three reviewed hashes."""

import argparse
import gzip
import hashlib
import io
import os
from pathlib import Path
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NAME = "rattle-vc-diff-0.2.0-dev.2-linux-x86_64"
PROGRAMS = {
    "scalar": "rattle-vcdiff",
    "avx2": "rattle-vcdiff-avx2",
    "avx512": "rattle-vcdiff-avx512",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def contents(rattle):
    report = ROOT / "reports/v02/r2/builds.sha256"
    lines = [line.split() for line in report.read_text().splitlines()]
    if len(lines) != len(PROGRAMS) or {name for _, name in lines} != set(PROGRAMS):
        raise SystemExit("Expected exactly the three tested programs")
    for digest, name in lines:
        binary = (ROOT / "build/v02/verified" / name).read_bytes()
        if sha(binary) != digest:
            raise SystemExit(f"{name} differs from the tested build")
        yield "bin/" + PROGRAMS[name], binary
    yield "README.md", (ROOT / "docs/release.md").read_bytes()
    for path in ("LICENSE", "NOTICE", "SPEC.md", "UPSTREAM.lock"):
        yield path, (ROOT / path).read_bytes()
    yield "example/old.txt", b"Hello, "
    yield "example/change.vcdiff", (bytes.fromhex("d6 c3 c4 00 00 01 07 00 0f 0e 00 07 02 01")
                                    + b"world!\n" + bytes.fromhex("17 08 00"))
    yield "example/expected.txt", b"Hello, world!\n"
    for filename in ("LICENSE-0BSD", "LICENSE-APACHE"):
        yield "notices/checksum/" + filename, (ROOT / "checksum" / filename).read_bytes()
    for filename in ("LICENSE", "NOTICE"):
        yield "notices/rattle/" + filename, (rattle / filename).read_bytes()
    root = rattle / "library/third_party"
    if not (root / "rust/COPYRIGHT").is_file():
        raise SystemExit("Missing Rattle library notices. Check --rattle-root.")
    for f in sorted(root.glob("*/*")):
        if f.is_file() and f.name.startswith(("LICENSE", "LICENCE", "NOTICE", "COPYING", "COPYRIGHT")):
            yield "notices/" + f.relative_to(rattle).as_posix(), f.read_bytes()


def package(rattle, directory):
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / (NAME + ".tar.gz")
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        target = Path(tmp) / archive.name
        with target.open("wb") as raw, gzip.GzipFile(fileobj=raw, filename="", mode="wb", mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w|") as tar:
                def add(name, data):
                    member = tarfile.TarInfo(NAME + "/" + name)
                    member.size = len(data)
                    member.mode = 0o755 if name.startswith("bin/") else 0o644
                    tar.addfile(member, io.BytesIO(data))

                manifest = []
                for name, data in contents(rattle):
                    add(name, data)
                    manifest.append(f"{sha(data)}  {name}\n")
                add("SHA256SUMS", "".join(manifest).encode())
        digest = sha(target.read_bytes())
        target.replace(archive)
        checksum = archive.with_suffix(".gz.sha256")
        checksum.write_text(f"{digest}  {archive.name}\n")
    print(f"{digest}  {archive}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/v02/release")
    default = ROOT.parent / "_toolchains/rattle"
    parser.add_argument("--rattle-root", type=Path, default=Path(os.environ.get("RATTLE_ROOT", default)))
    args = parser.parse_args()
    package(args.rattle_root / "rattle", args.output)
