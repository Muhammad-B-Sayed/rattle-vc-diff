#!/usr/bin/env python3
"""Recompute release speed ratios from the raw timings, without rebuilding."""

import argparse
import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path

REPORTS = Path(__file__).resolve().parents[1] / "reports"


def rows(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(folder, suite, cases, programs, rounds, passes=1, field=False):
    """A missing run, a duplicate or a failed program must never count as a win."""
    report = folder / (suite + ("-summary.csv" if field else "-times.csv"))
    summary = rows(report)
    table = {(row["case"], row["program"]): row for row in summary}
    require(len(table) == len(summary) and set(table) == {(c, p) for c in cases for p in programs},
            f"{suite}: duplicate, missing or unexpected summary row")
    times = defaultdict(dict)
    orders = defaultdict(list)
    for row in rows(folder / (suite + "-runs.csv")):
        key = row["case"], row["program"]
        sample = int(row.get("series", 1)), int(row["round"])
        ms = float(row["ms"])
        require(key in table and sample not in times[key], f"{suite}: unexpected {key} {sample}")
        require(math.isfinite(ms) and ms > 0, f"{suite}: invalid time for {key}")
        times[key][sample] = ms
        orders[key[0], sample].append(int(row["order"]))

    expected = {(i, j) for i in range(1, passes + 1) for j in range(rounds + 1)}
    ratios = defaultdict(list)
    for case in cases:
        active = []
        for name in programs:
            key = case, name
            row = table[key]
            if row.get("status", "ok") != "ok":
                require(field, f"{suite}: unexpected failed command for {key}")
                require(not times[key] and not row["median_ms"] and int(row["samples"]) == 0,
                        f"{suite}: failed command has timings for {key}")
                continue
            require(set(times[key]) == expected and int(row["samples"]) == rounds * passes,
                    f"{suite}: incomplete measurements for {key}")
            active.append(name)
        require("rattle" in active and set(active) - {"rattle", "before"},
                f"{suite}: no comparison for {case}")
        for sample in expected:
            require(sorted(orders[case, sample]) == list(range(len(active))),
                    f"{suite}: invalid run order for {case} {sample}")

        medians = {}
        for name in active:
            series = times[case, name]
            # Round 0 in each pass is a warm-up, even in the reversed pass.
            medians[name] = statistics.median(ms for (_, r), ms in series.items() if r)
            require(abs(medians[name] - float(table[case, name]["median_ms"])) < 1e-6,
                    f"{suite}: wrong median for {case} {name}")
        ours = medians.pop("rattle")
        best = min(ms for name, ms in medians.items() if name != "before")
        ratios["fastest rival"].append(best / ours)
        for name, ms in medians.items():
            row = table[case, name]
            if not field:
                wins = sum(times[case, "rattle"][s] < times[case, name][s] for s in expected if s[1])
                require(abs(float(row["ratio_to_rattle"]) - ms / ours) < 1e-6
                        and int(row["rattle_wins"]) == wins, f"{suite}: wrong comparison for {case} {name}")
                ratios[name].append(ms / ours)
    for name, values in ratios.items():
        print(f"{suite:9} {name:15} {statistics.geometric_mean(values):.4f}x   "
              f"{sum(v > 1 for v in values)}/{len(values)} lower medians")


def main(folder):
    inputs = {r["case"] for r in rows(REPORTS / "expanded/inputs.csv")}
    releases = {r["update"] for r in rows(folder / "file-checks.csv")}
    require(len(inputs) == 20 and len(releases) == 8, "unexpected input inventory")
    commands = rows(folder / "programs.csv")
    roster = {
        "normal": {"rattle", "lotlab-rust", "xdelta3", "open-vcdiff", "xdelta-rs", "before"},
        "pinned": {"rattle", "lotlab-rust", "before"},
        "release": {"rattle", "lotlab-rust", "xdelta3", "open-vcdiff"},
        "go": {"rattle", "lotlab-rust", "before"},
    }
    for suite, cases, count, passes in (
        ("normal", inputs, 10, 2), ("pinned", inputs, 10, 2),
        ("release", releases, 5, 1), ("single", {"go"}, 11, 1), ("ordinary", {"go"}, 5, 1),
    ):
        group = "go" if suite in ("single", "ordinary") else suite
        programs = [r["name"] for r in commands if r["suite"] == group]
        require(len(programs) == len(roster[group]) and set(programs) == roster[group],
                f"{suite}: wrong list of programs")
        check(folder, suite, cases, programs, count, passes)
    for suite, size in (("broad", 24), ("other", 6)):
        programs = [r["program"] for r in rows(folder / (suite + "-programs.csv"))]
        require(len(set(programs)) == len(programs) == size, f"{suite}: wrong number of programs")
        check(folder, suite, inputs, programs, 5, field=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", help="legacy report folder (default reports/rc1)")
    parser.add_argument("--v02", type=Path, nargs="+", metavar="DIR",
                        help="verify one or more Linux CLI matrix shards")
    parser.add_argument("--strict", action="store_true", help="fail if v02 coverage is incomplete")
    parser.add_argument("--csv", type=Path, help="write a new v02 summary CSV")
    args = parser.parse_args()
    if args.v02:
        if args.folder:
            parser.error("choose legacy or v02 evidence")
        from matrix.report import check_reports
        check_reports(args.v02, args.strict, args.csv)
    else:
        if args.strict or args.csv:
            parser.error("--strict and --csv require --v02")
        main(args.folder or REPORTS / "rc1")
