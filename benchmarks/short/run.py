#!/usr/bin/env python3
"""Compare tiny instruction pairs and consecutive literals on a warm tmpfs."""
import argparse
import csv
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from matrix.common import ROOT, digest, inventory, order, require
from matrix.run import guard


def timed(args, folder, case, programs, writer):
    known = inventory()["inputs/" + case]
    for key in ("source", "patch", "target"):
        original = args.root / "inputs" / case / key
        require(digest(original) == known[key + "_sha256"], f"changed {case} {key}")
        shutil.copyfile(original, folder / key)
    times = {name: [] for name in programs}
    out = folder / "result"
    for i in range(args.rounds + 1):
        for j, name in enumerate(order([case], i, programs)):
            guard()
            out.unlink(missing_ok=True)
            cmd = [args.timer, programs[name], folder / "source", folder / "patch", out]
            ns = subprocess.check_output(cmd, timeout=30).decode().split()
            require(len(ns) == 6 and float(ns[0]) > 0, "timer failure")
            require(digest(out) == known["target_sha256"], f"wrong {name} output on {case}")
            if i:
                times[name].append(float(ns[0]))
                writer.writerow([case, i, j, name, *ns, known["target_sha256"]])
        guard()
    for name in programs:
        wins = sum(a < b for a, b in zip(times["rattle"], times[name]))
        print(case, name, "median ms", statistics.median(times[name]), "Rattle wins", wins)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("rattle", "zaza", "retroarch", "output", "timer"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--rounds", type=int, default=200)
    p.add_argument("--root", type=Path, default=ROOT / "build/v02")
    p.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    args = p.parse_args()
    require(args.rounds > 0 and args.cpu in os.sched_getaffinity(0), "invalid rounds or CPU")
    os.sched_setaffinity(0, {args.cpu})
    programs = {k: getattr(args, k) for k in ("rattle", "zaza", "retroarch")}
    hashes = {k: digest(v) for k, v in programs.items()}
    args.output.mkdir(exist_ok=False, parents=True)
    path = args.output / "runs.csv"
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp, path.open("x", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["case", "round", "order", "program", "ms", "user_ms", "sys_ms", "rss_kib",
                         "minor_faults", "major_faults", "output_sha256"])
        for case in ("pairs", "dense"):
            timed(args, Path(tmp), case, programs, writer)
    require(hashes == {k: digest(v) for k, v in programs.items()}, "binary changed")
    report = dict(cpu=args.cpu, kernel=platform.release(), timer=digest(args.timer), programs=hashes,
                  rounds=args.rounds, runs=digest(path))
    (args.output / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
