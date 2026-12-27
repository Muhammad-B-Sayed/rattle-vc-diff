#!/usr/bin/env python3
"""Pool complete races with identical inputs. Exclude round zero in every series."""

import argparse
import csv
import math
from collections import defaultdict
from statistics import median
import sys
from pathlib import Path


def read(folder, name):
    with (folder / name).open(newline="") as stream:
        yield from csv.DictReader(stream)


def combine(folders):
    fingerprints = {}
    samples = defaultdict(list)
    statuses = {}
    for folder in folders:
        inputs = {row["case"]: row for row in read(folder, "inputs.csv")}
        if not inputs or (fingerprints and inputs != fingerprints):
            raise ValueError(f"{folder}: missing or mismatched inputs")
        fingerprints = inputs
        results = {(r["case"], r["program"]): r for r in read(folder, "summary.csv")}
        status = {key: r["status"].split()[0] for key, r in results.items()}
        if (statuses and statuses != status) or set(inputs) != {case for case, _ in results}:
            raise ValueError(f"{folder}: inconsistent programs, cases or errors")
        statuses = status
        rounds = defaultdict(dict)
        for r in read(folder, "runs.csv"):
            key = r["case"], r["program"]
            i = int(r["round"])
            if status[key] != "ok" or i in rounds[key]:
                raise ValueError(f"{folder}: unexpected measurement {key} {i}")
            rounds[key][i] = float(r["ms"])
        for key, result in results.items():
            if status[key] == "ok":
                n = int(result["samples"])
                if not n or set(rounds[key]) != set(range(n + 1)):
                    raise ValueError(f"{folder}: incomplete series {key}")
                samples[key].extend(rounds[key][i] for i in range(1, n + 1))
    rows = csv.writer(sys.stdout, lineterminator="\n")
    rows.writerow(["case", "program", "status", "samples", "median_ms", "p95_ms"])
    for key, status in sorted(statuses.items()):
        values = sorted(samples[key])
        if values:
            p95 = values[math.ceil(.95 * len(values)) - 1]
            rows.writerow([*key, status, len(values), f"{median(values):.7f}", f"{p95:.6f}"])
        else:
            rows.writerow([*key, status, 0, "", ""])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    combine(parser.parse_args().folders)
