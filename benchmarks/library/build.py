#!/usr/bin/env python3
"""Build the checked Rattle entry points and local native library adapters."""
import argparse
import os
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from matrix.common import ROOT, digest, require

HD = "06961361340085ddb2a551775dc402172b8ca67c"
RETRO = "69d936201c48d3e8bd29ab0d399acfd47ab8edab"
RETRO_FILES = {
    "include/boolean.h": "9ae2871b702c3c7d89b5e0e40de28895e72bd0177e1d6da32cde6f59e46bb36e",
    "include/retro_common_api.h": "e7a811f84a29193bdb6aa2a4586c072b569fe8c039bbb17b658c58927e14f37a",
    "encodings/encoding_vcdiff.c": "b95f430a1f2d6d40b46883a3821abb217ee4aa164a41f52e9d23c8dc169955f5",
    "include/encodings/encoding_vcdiff.h": "7c0645f67349a0f4e86d61d31e49422f65e6690fe836f12a8254f477c5c3176a",
}
LOTLAB_MANIFEST = "0a564f43e1bf2d850bf3790b9ee5a7bcbdd6296a1c398b7f161439f290ab74cd"


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def obtain(args, url, name, sha):
    path = args.cache / name
    if not path.exists() and args.fetch:
        with tempfile.TemporaryDirectory(dir=args.cache) as scratch:
            tmp = Path(scratch) / "download"
            run("curl", "-q", "-fsSL", "--proto", "=https", "--max-time", "60",
                "--max-filesize", "6000000", url, "-o", tmp)
            require(digest(tmp) == sha, f"unexpected download {name}")
            tmp.rename(path)
    require(digest(path) == sha, f"unexpected source {path}")
    return path


def native(args, work):
    sources = work / "sources"
    sources.mkdir()
    pins = runpy.run_path(str(ROOT / "scripts/check-upstream/check.py"))["PINS"]
    pins[HD] = ("sisong/HDiffPatch", "8f44accc37714a51a8e06ebd81d244ffb8e646ad4456bd2cfea75f17924f498e")
    for commit, (repo, sha) in pins.items():
        url = f"https://codeload.github.com/{repo}/tar.gz/{commit}"
        archive = obtain(args, url, commit + ".tar.gz", sha)
        with tarfile.open(archive) as tar:
            tar.extractall(sources, filter="data")
    for file, sha in RETRO_FILES.items():
        url = f"https://raw.githubusercontent.com/libretro/RetroArch/{RETRO}/libretro-common/{file}"
        target = sources / "retro" / file.removeprefix("include/")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(obtain(args, url, target.name, sha), target)
    options = []
    if args.zig:
        if subprocess.check_output([args.zig, "version"], text=True).strip() != "0.16.0":
            raise SystemExit("Zaza measurements require Zig 0.16.0")
        revision = "2eaf4803f8515cc79ef0551278d9ba076d48e758"
        url = f"https://raw.githubusercontent.com/braheezy/zaza/{revision}/src/patches/xdelta.zig"
        code = obtain(args, url, "xdelta.zig", "ac250f0d5cbb460d2703fc2c49d3edb9d9f7a00e9432c93a794bb5208b54815e")
        shutil.copyfile(code, work / "xdelta.zig")
        shutil.copyfile(HERE / "zaza.zig", work / "zaza.zig")
        obj = work / "zaza.o"
        run(args.zig, "build-obj", "-j1", "-O", "ReleaseFast", "-mcpu=x86_64_v3", "-lc", "--dep", "libzaza",
            f"-Mroot={work / 'zaza.zig'}", f"-Mlibzaza={HERE / 'libzaza.zig'}", f"-femit-bin={obj}")
        options.append(f"-DZAZA_OBJECT={obj}")
    cmake = work / "cmake"
    run("cmake", "-S", HERE, "-B", cmake, f"-DSOURCES={sources}",
        "-DCMAKE_POLICY_VERSION_MINIMUM=3.5", "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_C_FLAGS=-march=x86-64-v3", "-DCMAKE_CXX_FLAGS=-march=x86-64-v3", *options)
    run("cmake", "--build", cmake, "-j1", "--target", "memory-c")
    shutil.copy2(cmake / "memory-c", args.output)

    rust = args.comparison / "rust"
    manifest = rust / "sources.sha256"
    require(digest(manifest) == LOTLAB_MANIFEST, "unexpected Lotlab source manifest")
    for line in manifest.read_text().splitlines():
        sha, file = line.split("  ", 1)
        if file.startswith("upstream/lotlab/"):
            src = rust / file
            require(digest(src) == sha, f"wrong Lotlab source {file}")
            dest = work / file.removeprefix("upstream/")
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, dest)
    shutil.copytree(HERE / "rust", work / "rust", ignore=shutil.ignore_patterns("target"))
    os.environ.pop("CARGO_ENCODED_RUSTFLAGS", None)
    os.environ["RUSTFLAGS"] = "-C target-cpu=x86-64-v3"
    run("cargo", "build", "--offline", "--locked", "--release", "--jobs", "1",
        "--manifest-path", work / "rust/Cargo.toml", "--target-dir", work / "target")
    shutil.copy2(work / "target/release/memory-rust", args.output)


def rattle(args, work, modes, flags):
    prefix = str(work / "bazel-")
    run(args.bzl, "build", "--jobs=1", "--local_resources=cpu=1", "--symlink_prefix=" + prefix,
        *flags, *("//benchmarks/library:library_" + mode for mode in modes))
    for mode in modes:
        exe = Path(prefix + "bin/benchmarks/library/library_" + mode)
        verdict = exe.with_suffix(".verdict")
        require(digest(exe) == digest(verdict), f"verdict mismatch: {mode}")
        shutil.copy2(exe, args.output / mode)
        shutil.copy2(verdict, args.output / (mode + ".verdict"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--comparison", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--cache", type=Path, default=ROOT / "build/v02/library-cache")
    p.add_argument("--bzl", default="bazel", help="Bazel or wrapper executable")
    p.add_argument("--zig", type=Path, help="optional Zig 0.16.0 executable for Zaza")
    p.add_argument("--fetch", action="store_true", help="download missing pinned C/C++ source files")
    p.add_argument("--avx512", action="store_true")
    args = p.parse_args()
    args.cache = args.cache.resolve()
    args.output = args.output.resolve()
    args.output.mkdir(exist_ok=False, parents=True)
    args.cache.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=args.output) as tmp:
        work = Path(tmp)
        rattle(args, work, ["scalar", "avx2"], [])
        if args.avx512:
            rattle(args, work, ["avx512"], ["--define=vcdiff=avx512"])
        native(args, work)
    hashes = {p.name: digest(p) for p in sorted(args.output.iterdir())}
    (args.output / "hashes.json").write_text(json.dumps(hashes, indent=2) + "\n")


if __name__ == "__main__":
    main()
