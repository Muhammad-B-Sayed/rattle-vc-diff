#!/usr/bin/env python3
"""Time the actual xdelta3 update pairs retained by scripts/check-corpora.py."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile

import race


def check_hash(path, expected):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"Unexpected input: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("pairs", "inventory", "programs", "output", "helper"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--seed", type=int, default=18044)
    parser.add_argument("--work-dir", type=Path, help="output filesystem, default is --pairs")
    parser.add_argument("--cases", nargs="+", help="time selected pairs, in inventory order")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    os.environ.pop("XDELTA", None)
    os.environ["LC_ALL"] = "C"
    programs = json.loads(args.programs.read_text())
    rng = random.Random(args.seed)
    with args.inventory.open() as f:
        pairs = {r["group"]: r for r in csv.DictReader(f)
                 if r["encoder"] == "xdelta3" and (args.pairs / r["group"]).is_dir()}
    if not programs or len(pairs) != 8:
        raise ValueError("need programs and all eight verified update pairs")
    if args.cases and not set(args.cases).issubset(pairs):
        parser.error("unknown release pair")
    with tempfile.TemporaryDirectory(dir=args.work_dir or args.pairs) as work, args.output.open("x") as log:
        output = Path(work) / "output"
        writer = csv.writer(log, lineterminator="\n")
        writer.writerow(["case", "round", "order", "program", "ms", "user_ms", "sys_ms",
                         "rss_KiB", "minor_faults", "major_faults"])
        for case, row in pairs.items():
            if args.cases and case not in args.cases:
                continue
            folder = args.pairs / case
            for name in ("source", "patch", "target"):
                check_hash(folder / name, row[name + "_sha256"])
            paths = dict(source=folder / "source", patch=folder / "patch",
                         output=output, capacity=row["target_bytes"])
            print(case, flush=True)
            for i in range(args.rounds + 1):
                order = list(programs)
                rng.shuffle(order)
                for rank, name in enumerate(order):
                    race.require_idle()
                    output.unlink(missing_ok=True)
                    output.with_suffix(".part").unlink(missing_ok=True)
                    cmd = [v.format(**paths) for v in programs[name]]
                    stats = subprocess.check_output([args.helper, *cmd], text=True, timeout=180).split()
                    if len(stats) != 6:
                        raise ValueError(f"unexpected measurements for {case}/{name}")
                    subprocess.run(["cmp", "--", folder / "target", output], check=True, timeout=120)
                    race.require_idle()
                    writer.writerow([case, i, rank, name, *stats])
                    log.flush()


if __name__ == "__main__":
    main()
