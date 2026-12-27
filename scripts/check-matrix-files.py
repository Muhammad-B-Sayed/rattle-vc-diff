#!/usr/bin/env python3
"""Compare each requested executable against the independently pinned target files."""
import argparse
import csv
from pathlib import Path
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from matrix.common import digest, inventory, require
from matrix.run import input_record


def exercise(args):
    pinned = dict((name, sha) for sha, name in
                  (line.split() for line in args.hashes.read_text().splitlines()))
    binaries = {name: args.bin_dir / name for name in args.variants}
    for name, file in binaries.items():
        require(digest(file) == pinned[name], f"{name} hash mismatch")
    os.environ.pop("XDELTA", None)
    report = csv.writer(sys.stdout, lineterminator="\n")
    report.writerow(["case", "format", "bytes", "patch_sha256", "target_sha256", *binaries])
    for case, info in inventory().items():
        if case not in args.cases:
            continue
        folder = args.root / case
        for fmt in args.formats:
            record = input_record(folder, fmt, info)
            patch = folder / ("patch" if fmt == "plain" else fmt)
            target = folder / "target"
            size = target.stat().st_size
            for name, file in binaries.items():
                with tempfile.TemporaryDirectory(dir=args.work_dir) as directory:
                    out = Path(directory) / "result"
                    command = [file, folder / "source", patch, out, "--max-output-bytes", str(size)]
                    subprocess.run(command, check=True, timeout=120, stdin=subprocess.DEVNULL)
                    subprocess.run(["cmp", "--", out, target], check=True, timeout=120)
            report.writerow([case, fmt, size, record["patch_sha256"], record["target_sha256"],
                             *["pass" for _ in binaries]])
            sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "build/v02")
    parser.add_argument("--bin-dir", type=Path, default=ROOT / "build/v02/verified")
    parser.add_argument("--hashes", type=Path, default=ROOT / "reports/v02/r2/builds.sha256")
    parser.add_argument("--variants", nargs="+", choices=("scalar", "avx2", "avx512"), default=["scalar", "avx2"])
    parser.add_argument("--cases", nargs="+", choices=inventory(), default=list(inventory()))
    parser.add_argument("--formats", nargs="+", choices=("plain", "checked", "xdelta"), default=["plain", "checked"])
    parser.add_argument("--work-dir", type=Path)
    exercise(parser.parse_args())
