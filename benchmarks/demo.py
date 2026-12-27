#!/usr/bin/env python3
"""Repeat the two Linux file comparisons in the 0.2 video using the packaged command."""
import argparse
import csv
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tempfile

from matrix.common import ROOT, digest, inventory, require, rows
from matrix.run import guard

DEMO = ROOT / "reports/v02/release/demo"


def write(path, records):
    with path.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def programs(args):
    result = {"normal": {}, "release": {}}
    binaries = {"rattle": args.candidate, "before": ROOT / "build/verified/scalar",
                "timer": args.root / "time-one"}
    for row in rows(DEMO / "commands.csv"):
        name = row["program"]
        if name not in binaries:
            folder = "rust/bin" if name == "lotlab-rust" else "bin"
            binaries[name] = args.comparison / folder / row["executable"]
        exe = binaries[name].resolve()
        require(digest(exe) == row["sha256"], f"unexpected executable for {name}")
        if name != "timer":
            result[row["suite"]][name] = [str(exe), *row["arguments"].split()]
    return result


def patches(args, work, commands):
    program_file = work / "commands.json"
    program_file.write_text(json.dumps(commands))
    original = list(rows(ROOT / "reports/expanded/inputs.csv"))
    records = []
    for series, cases in enumerate([original, original[::-1]], 1):
        result = work / f"pass{series}"
        subprocess.run([sys.executable, "-B", ROOT / "benchmarks/race.py",
                        "--programs", program_file, "--output", result,
                        "--archive-dir", args.comparison / "archives", "--seed", str(81220 + series),
                        "--rounds", "10", "--cases", *(r["case"] for r in cases)], check=True)
        require(list(rows(result / "inputs.csv")) == cases, "unexpected patch inventory")
        report = list(rows(result / "summary.csv"))
        require(len(report) == 120 and all(r["status"] == "ok" and r["samples"] == "10"
                                           for r in report), "missing or failed comparison")
        records.extend(dict(series=series, **r) for r in rows(result / "runs.csv"))
    write(args.output / "twenty-runs.csv", records)
    summary = []
    for case in original:
        name = case["case"]
        times = {}
        for program in commands:
            values = [float(r["ms"]) for r in records if r["case"] == name and
                      r["program"] == program and int(r["round"])]
            require(len(values) == 20, "incomplete patch series")
            times[program] = statistics.median(values)
        for program, ms in times.items():
            summary.append(dict(case=name, program=program, median_ms=ms, ratio_to_r4=ms/times["rattle"]))
    write(args.output / "twenty-medians.csv", summary)


def go(args, work, commands):
    folder = args.root / "pairs/go"
    known = inventory()["pairs/go"]
    for kind in ("source", "patch", "target"):
        require(digest(folder / kind) == known[kind + "_sha256"], f"changed Go {kind}")
    out = work / "result"
    paths = dict(source=folder / "source", patch=folder / "patch", output=out)
    rng = random.Random(18044)
    records = []
    for i in range(6):
        names = list(commands)
        rng.shuffle(names)
        for j, name in enumerate(names):
            guard()
            out.unlink(missing_ok=True)
            argv = [part.format(**paths) for part in commands[name]]
            timed = subprocess.check_output([args.root / "time-one", *argv], timeout=90).decode().split()
            require(len(timed) == 6 and float(timed[0]) > 0, "timer failure")
            subprocess.run(["cmp", out, folder / "target"], check=True)
            keys = ("ms", "user_ms", "sys_ms", "rss_KiB", "minor_faults", "major_faults")
            records.append(dict(case="go", round=i, order=j, program=name, **dict(zip(keys, timed))))
    write(args.output / "go.csv", records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--comparison", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=ROOT / "build/v02")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.environ.pop("XDELTA", None)
    commands = programs(args)
    args.output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        patches(args, Path(tmp), commands["normal"])
        go(args, Path(tmp), commands["release"])
    require(programs(args) == commands, "commands changed")
    guard()
