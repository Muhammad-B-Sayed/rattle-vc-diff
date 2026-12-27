#!/usr/bin/env python3
"""Compare four Linux decoders on warm plain patches, or check a saved series."""
import argparse
import csv
import gzip
import hashlib
import itertools
import json
import math
import mmap
import os
from pathlib import Path
import platform
import re
import resource
from statistics import median
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from matrix.common import ROOT, STATS, commands, digest, inventory, order, require

BASE = ROOT / "build/v02"
HELPER = BASE / "time-one"
TIMER_SHA = "10e07e84eca8e0abea0e06756df73ec7feb39375d823979838fff62524550eee"
LOT = next(c for c in commands(BASE / "compare") if c[0] == "lotlab-rust")
NAMES = ("v1", "r2", "candidate", "lotlab")
RAW = ("manifest.json", "runs.jsonl.gz")
LIMIT = 1 << 31


def pins(sha):
    require(isinstance(sha, str) and re.fullmatch("[0-9a-f]{64}", sha), "invalid candidate digest")

    def scalar(report):
        lines = (ROOT / "reports" / report / "builds.sha256").read_text().splitlines()
        return next(line.split()[0] for line in lines if line.split()[1] == "scalar")

    return dict(v1=scalar("rc1"), r2=scalar("v02/r2"), candidate=sha, lotlab=LOT[3])


def masks(parts):
    cpus = []
    for part in parts:
        for item in part.split(","):
            first, _, last = item.partition("-")
            cpus.extend(range(int(first), int(last or first) + 1))
    return sorted(cpus)


def guard(start):
    if log := os.getenv("VCDIFF_LOAD_LOG"):
        path = Path(log)
        with path.open("rb") as f:
            st = os.fstat(f.fileno())
            f.seek(max(0, st.st_size - 2048))
            lines = f.read().splitlines()
        paused = path.with_name("paused")
        require(lines and lines[-1].split()[-1:] == [b"ok"]
                and 0 <= time.time_ns() - st.st_mtime_ns < 10**10
                and (not paused.exists() or paused.stat().st_mtime_ns < start),
                "busy or stale load log, discard the series")


def validate(meta, sha):
    expected = inventory()
    require(meta["version"] == 1 and meta["arch"] == "x86_64" and meta["page_size"] == 4096
            and meta["timer"] == TIMER_SHA and meta["programs"] == pins(sha)
            and meta["release_limit"] == LIMIT, "wrong platform, limit or binary pin")
    require(re.fullmatch("[0-9a-f]{16}", meta["host"])
            and all(meta[k] for k in ("model", "kernel", "policy", "filesystem")), "bad host")
    require(type(meta["rounds"]) is int and meta["rounds"] > 0, "bad round count")
    for key, allowed in (("cases", expected), ("pages", ("off", "allowed")),
                         ("affinity", ("single", "normal"))):
        values = meta[key]
        require(values and len(set(values)) == len(values) and set(values) <= set(allowed),
                f"invalid or duplicate {key}")
    cpus = meta["cpus"]
    require(all(type(c) is int and c >= 0 for c in cpus) and cpus == sorted(set(cpus))
            and meta["single"] in cpus and ("normal" not in meta["affinity"] or len(cpus) > 1),
            "bad CPU mask")
    require(meta["storage"] == ("tmpfs" if meta["filesystem"] == "tmpfs" else "disk"),
            "wrong storage label")
    require(set(meta["inputs"]) == set(meta["cases"]), "missing or extra inputs")
    for case, info in meta["inputs"].items():
        for kind in ("patch", "source", "target"):
            size, key = kind + "_bytes", kind + "_sha256"
            require(info[key] == expected[case][key] and type(info[size]) is int
                    and info[size] >= int(kind != "source")
                    and info[size] == int(expected[case].get(size, info[size])),
                    f"wrong {case} {kind}")


def input_info(case):
    info = {}
    for kind in ("patch", "source", "target"):
        path = BASE / case / kind
        info[kind + "_sha256"] = digest(path)
        info[kind + "_bytes"] = path.stat().st_size
    return info


def cells(meta):
    return itertools.product(meta["cases"], meta["pages"], meta["affinity"])


def measure(meta, cell, argv, directory):
    import tempfile
    from matrix.run import cache_inputs

    case, pages, affinity = cell
    mask = [meta["single"]] if affinity == "single" else meta["cpus"]
    info = meta["inputs"][case]
    source, patch = BASE / case / "source", BASE / case / "patch"
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        out = Path(tmp) / "output"
        command = [HELPER, "--matrix", pages, "time", "-", argv[0], *(
            token.format(source=source, patch=patch, output=out) for token in argv[1:])]
        resident, total = cache_inputs([source, patch], "warm")
        guard(meta["start"])
        try:
            os.sched_setaffinity(0, mask)
            require(os.sched_getaffinity(0) == set(mask), "affinity failed")
            proc = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  check=True, cwd=tmp)
        finally:
            os.sched_setaffinity(0, meta["cpus"])
        guard(meta["start"])
        size, sha = out.stat().st_size, digest(out)
        require(size == info["target_bytes"] and sha == info["target_sha256"], "wrong output")
        stats = {k: (float(v) if k.endswith("ms") else int(v))
                 for k, v in zip(STATS, proc.stdout.split(), strict=True)}
        return dict(mask=mask, resident=resident, total=total, size=size, sha256=sha, **stats)


def run(args):
    from matrix.run import POLICY
    start = time.time_ns()
    guard(start)
    cpus = sorted(os.sched_getaffinity(0))
    require(not args.cpus or masks(args.cpus) == cpus, "--cpus must match inherited taskset")
    single = args.single if args.single is not None else cpus[0]
    files = dict(v1=ROOT / "build/verified/scalar", r2=BASE / "r2/verified/scalar",
                 candidate=args.candidate.resolve(), lotlab=LOT[1])
    hashes = pins(args.sha256)

    def verify():
        require(digest(HELPER) == TIMER_SHA, "unexpected time-one binary")
        for name, path in files.items():
            require(digest(path) == hashes[name], f"unpinned {name}")

    verify()
    directory = (args.disk_dir or Path("/dev/shm")).resolve()
    fs = subprocess.check_output(["findmnt", "-n", "-o", "FSTYPE", "-T", directory],
                                 text=True).strip()
    require((fs == "tmpfs") == (args.disk_dir is None), "unexpected output filesystem")
    model = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                 if line.startswith("model name"))
    meta = dict(version=1, start=start, arch=platform.machine(), model=model, kernel=platform.release(),
                host=hashlib.sha256(Path("/etc/machine-id").read_bytes()).hexdigest()[:16],
                page_size=mmap.PAGESIZE, policy=POLICY.read_text().strip(), nice=os.nice(0),
                guarded=bool(os.getenv("VCDIFF_LOAD_LOG")), filesystem=fs,
                storage="disk" if args.disk_dir else "tmpfs", programs=hashes, timer=TIMER_SHA,
                release_limit=LIMIT, cpus=cpus, single=single, cases=args.cases, rounds=args.rounds,
                pages=args.pages, affinity=args.affinity or (["single", "normal"] if len(cpus) > 1
                                                          else ["single"]), inputs={})
    for case in args.cases:
        guard(start)
        meta["inputs"][case] = input_info(case)
    validate(meta, args.sha256)
    folder = args.output
    folder.mkdir(parents=True, exist_ok=False)
    (folder / RAW[0]).write_text(json.dumps(meta, indent=2) + "\n")
    with gzip.open(folder / RAW[1], "xt", compresslevel=1) as log:
        for cell in cells(meta):
            print(*cell, flush=True)
            for number in range(args.rounds + 1):
                for pos, name in enumerate(order(cell, number, NAMES)):
                    if name == "lotlab":
                        argv = [str(files[name]), *LOT[2]]
                    else:
                        argv = [str(files[name]), "{source}", "{patch}", "{output}"]
                        if cell[0].startswith("pairs/"):
                            argv.append(str(LIMIT))
                    row = measure(meta, cell, argv, directory)
                    log.write(json.dumps(dict(cell=cell, round=number, position=pos, program=name,
                                              **row), separators=(",", ":")) + "\n")
    verify()
    require(meta["policy"] == POLICY.read_text().strip(), "THP policy changed")
    for case in args.cases:
        guard(start)
        require(input_info(case) == meta["inputs"][case], f"{case} changed during run")
    guard(start)
    (folder / "complete").write_text("".join(digest(folder / name) + "\n" for name in RAW))


def check(folder, sha, csv_path):
    """Rebuild the schedule and summary without the timer, binaries or input files."""
    import io
    require((folder / "complete").read_text().splitlines() == [digest(folder / f) for f in RAW],
            "incomplete or changed series")
    meta = json.loads((folder / RAW[0]).read_text())
    validate(meta, sha if sha is not None else meta["programs"]["candidate"])
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("host", "case", "pages", "affinity", "cpus", "storage", "program",
                     "rounds", "median_ms", "p95_ms", "cpu_ms", "peak_rss_KiB", "minor_faults",
                     "major_faults", "ratio_to_candidate", "paired_ratio", "candidate_wins"))
    with gzip.open(folder / RAW[1], "rt") as lines:
        for cell in cells(meta):
            case, pages, affinity = cell
            mask = [meta["single"]] if affinity == "single" else meta["cpus"]
            info = meta["inputs"][case]
            count = sum((info[k] + 4095) // 4096 for k in ("source_bytes", "patch_bytes"))
            times = {n: [] for n in NAMES}
            for number in range(meta["rounds"] + 1):
                for pos, name in enumerate(order(cell, number, NAMES)):
                    label = f"{case} {pages} {affinity} round {number} {name}"
                    line = next(lines, None)
                    require(line, f"{label}: missing run")
                    row = json.loads(line)
                    require((row["cell"], row["round"], row["position"], row["program"]) ==
                            (list(cell), number, pos, name), f"{label}: wrong order")
                    require(row["mask"] == mask and row["thp_disabled"] == int(pages == "off")
                            and row["resident"] == row["total"] == count,
                            f"{label}: wrong CPU, pages or residency")
                    require(row["sha256"] == info["target_sha256"] and row["size"] == info["target_bytes"],
                            f"{label}: wrong output")
                    require(all(type(row[k]) in (int, float) and math.isfinite(row[k]) and row[k] >= 0
                                for k in STATS) and row["ms"] > 0
                            and all(type(row[k]) is int for k in STATS if not k.endswith("ms"))
                            and not any(row[k] for k in ("sync_ms", "samples", "anon_KiB", "private_KiB")),
                            f"{label}: invalid measurement")
                    if number:
                        times[name].append(row)
            ours = [r["ms"] for r in times["candidate"]]
            for name, rows in times.items():
                wall = [r["ms"] for r in rows]
                ratios = [t / c for t, c in zip(wall, ours, strict=True)]
                writer.writerow((meta["host"], *cell, " ".join(map(str, mask)), meta["storage"],
                                 name, len(rows), median(wall), sorted(wall)[math.ceil(.95 * len(rows)) - 1],
                                 round(median(r["user_ms"] + r["sys_ms"] for r in rows), 4),
                                 max(r["rss_KiB"] for r in rows), median(r["minor_faults"] for r in rows),
                                 median(r["major_faults"] for r in rows), median(wall) / median(ours),
                                 median(ratios), sum(r > 1 for r in ratios)))
        require(next(lines, None) is None, "unexpected extra run")
    summary = folder / "summary.csv"
    data = output.getvalue()
    if summary.exists():
        require(summary.read_text() == data, "summary differs from raw records")
    path = csv_path or summary
    if not path.exists():
        with path.open("x") as f:
            f.write(data)
    else:
        require(path.read_text() == data, "refusing to overwrite different CSV")
    print(f"Verified {len(meta['cases'])} cases, {meta['rounds']} timed rounds per cell. CSV {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path, metavar="DIR", help="verify an existing series offline")
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--sha256", help="required for timing, optional external pin for checking")
    parser.add_argument("--output", type=Path, help="new results directory")
    parser.add_argument("--csv", type=Path, help="alternative summary path")
    parser.add_argument("--disk-dir", type=Path, help="existing disk directory instead of /dev/shm")
    parser.add_argument("--cases", choices=inventory(), nargs="+", default=list(inventory()))
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--cpus", nargs="+", help="assert inherited mask, e.g. 6-8 or 6 7 8")
    parser.add_argument("--single", type=int, help="one CPU in the inherited mask, default first")
    parser.add_argument("--pages", nargs="+", choices=("off", "allowed"), default=["off", "allowed"])
    parser.add_argument("--affinity", nargs="+", choices=("single", "normal"))
    args = parser.parse_args()
    if args.check:
        require(not args.output and not args.candidate, "pass --check DIR separately from timing")
        check(args.check, args.sha256, args.csv)
        return
    if not (args.candidate and args.sha256 and args.output):
        parser.error("timing needs --candidate PATH --sha256 SHA --output DIR")
    require(not args.output.exists(), "results directory already exists")
    require(args.rounds > 0, "bad round count")
    for axis in (args.cases, args.pages, args.affinity or []):
        require(len(axis) == len(set(axis)), "duplicate cells")
    os.environ.pop("XDELTA", None)
    os.environ["LC_ALL"] = "C"
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    run(args)
    check(args.output, args.sha256, args.csv)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, EOFError, subprocess.CalledProcessError) as e:
        sys.exit(f"progress: {e}")
