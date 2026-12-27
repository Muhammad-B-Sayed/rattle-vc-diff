#!/usr/bin/env python3
"""Measure repeated in-process decodes, checking each full output outside the clock."""
import argparse
import csv
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from matrix.common import AXES, ROOT, digest, inventory, order, require
from matrix.prepare import integer
from matrix.run import guard, input_record, POLICY

RATTLE = ("scalar", "avx2", "avx512")
C = ("xdelta3", "open-vcdiff", "hpatchz", "retroarch", "zaza")
RUST = ("lotlab", "oxidelta")
MODES = RATTLE + C + RUST
V4 = {"avx512f", "avx512bw", "avx512cd", "avx512dq", "avx512vl", "avx512vbmi",
      "avx512_vbmi2", "avx512_vnni", "avx512_vpopcntdq"}


def programs(folder, modes, hashes):
    paths = {}
    for mode in modes:
        name = "memory-c" if mode in C else "memory-rust" if mode in RUST else mode
        exe = folder / name
        require(digest(exe) == hashes[name], f"binary changed: {name}")
        if mode in RATTLE:
            require(digest(exe.with_suffix(".verdict")) == hashes[name], f"wrong verdict: {mode}")
        paths[mode] = [exe] if mode in RATTLE else [exe, mode]
    return paths


def corrupt(src, damaged):
    # Change the checksum alone. Keep all target bytes and instruction bytes intact.
    shutil.copyfile(src, damaged)
    with damaged.open("r+b") as f:
        if f.read(5)[4] == 4:
            f.seek(integer(f), 1)
        flag = f.read(1)[0]
        require(flag & 4, "expected a checksum in the first window")
        if flag & 3:
            integer(f)
            integer(f)
        integer(f)
        integer(f)
        require(f.read(1) == b"\0", "compressed patch")
        for _ in range(3):
            integer(f)
        start = f.tell()
        value = f.read(1)[0]
        f.seek(start)
        f.write(bytes([value ^ 1]))


def trial(command, folder, patch, out, count, expected):
    out.unlink(missing_ok=True)
    guard()
    proc = subprocess.run([*command, folder / "source", patch, folder / "target", out, str(count)],
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=600)
    guard()
    if proc.returncode == 1:
        require(not out.exists(), "a rejecting adapter wrote output")
        return dict(status="rejected", error=proc.stderr.decode(errors="replace")[:320])
    require(proc.returncode == 0, f"{command} exit {proc.returncode}: {proc.stderr[:320]!r}")
    samples = [int(x) for x in proc.stdout.splitlines()]
    require(len(samples) == count and min(samples) > 0, "missing or invalid timestamps")
    actual = digest(out)
    require(actual == expected, "incorrect final output")
    return dict(status="ok", sha256=actual, ns=samples)


def collect(args, modes):
    hashes = json.loads((args.bin / "hashes.json").read_text())
    paths = programs(args.bin, modes, hashes)
    cases = inventory()
    inputs = {c + "/" + f: input_record(args.root / c, f, cases[c])
              for c in args.cases for f in args.formats}
    info = dict(cases=args.cases, formats=args.formats, modes=modes, rounds=args.rounds,
                iterations=args.iterations, cpu=args.cpu, kernel=platform.release(),
                model=next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                           if line.startswith("model name")),
                thp=POLICY.read_text().strip(), process_thp=next(
                    line.split()[-1] for line in Path("/proc/self/status").read_text().splitlines()
                    if line.startswith("THP_enabled:")), inputs=inputs, hashes=hashes)
    args.output.mkdir(parents=True, exist_ok=False)
    manifest = args.output / "manifest.json"
    manifest.write_text(json.dumps(info, indent=2) + "\n")
    log = args.output / "library.jsonl"
    with log.open("x") as stream, tempfile.TemporaryDirectory(dir=args.output) as tmp:
        out = Path(tmp) / "output"
        bad = Path(tmp) / "damaged"
        for key, record in inputs.items():
            case, fmt = key.rsplit("/", 1)
            folder = args.root / case
            patch = folder / ("patch" if fmt == "plain" else fmt)
            print(case, fmt, flush=True)
            if fmt != "plain":
                corrupt(patch, bad)
            active = list(modes)
            for number in range(args.rounds + 1):
                for position, mode in enumerate(order((case, fmt), number, active)):
                    count = args.iterations + 1 if number else 1
                    row = trial(paths[mode], folder, patch, out, count, record["target_sha256"])
                    if number == 0 and row["status"] == "ok" and fmt != "plain":
                        probe = trial(paths[mode], folder, bad, out, 1, record["target_sha256"])
                        if probe["status"] != "rejected":
                            row = dict(status="accepted_bad_checksum")
                        else:
                            row["bad_checksum"] = "rejected"
                    stream.write(json.dumps(dict(case=case, format=fmt, mode=mode,
                                                 round=number, order=position) | row) + "\n")
                    stream.flush()
                    if row["status"] != "ok":
                        print(mode, row["status"], file=sys.stderr)
                        require(number == 0 and mode not in RATTLE, f"failed {case} {mode} round {number}")
                        active.remove(mode)
            require(input_record(folder, fmt, cases[case]) == record, "inputs changed during run")
    programs(args.bin, modes, hashes)
    (args.output / "complete").write_text(digest(manifest) + "\n" + digest(log) + "\n")


def check(folder, output):
    manifest, log = folder / "manifest.json", folder / "library.jsonl"
    require((folder / "complete").read_text().splitlines() == [digest(manifest), digest(log)],
            "incomplete library series")
    meta = json.loads(manifest.read_text())
    cases = inventory()
    records = []
    require("scalar" in meta["modes"] and meta["rounds"] > 0 and meta["iterations"] > 0, "empty series")
    for key, allowed in (("cases", cases), ("formats", AXES["formats"]), ("modes", MODES)):
        names = meta[key]
        require(names and len(names) == len(set(names)) and set(names) <= set(allowed), f"bad {key}")
    for mode in meta["modes"]:
        if mode in RATTLE:
            require(meta["hashes"][mode] == meta["hashes"][mode + ".verdict"], "wrong verdict hash")
    require(set(meta["inputs"]) == {c + "/" + f for c in meta["cases"] for f in meta["formats"]},
            "unexpected inputs")
    with log.open() as lines:
        for case in meta["cases"]:
            for fmt in meta["formats"]:
                info = meta["inputs"][case + "/" + fmt]
                expected = cases[case]
                require(info["target_sha256"] == expected["target_sha256"]
                        and info["source_sha256"] == expected["source_sha256"]
                        and info["target_bytes"] == int(expected["target_bytes"])
                        and (info["patch_sha256"] == expected["patch_sha256"]) == (fmt == "plain"),
                        "wrong fixture")
                active = list(meta["modes"])
                times = {m: [] for m in active}
                failed = {}
                for n in range(meta["rounds"] + 1):
                    for rank, mode in enumerate(order((case, fmt), n, active)):
                        row = json.loads(next(lines, "null"))
                        require(row and (row["case"], row["format"], row["mode"], row["round"],
                                         row["order"]) == (case, fmt, mode, n, rank), "missing or duplicate run")
                        if row["status"] != "ok":
                            require(not n and mode not in RATTLE and "ns" not in row
                                    and row["status"] in ("rejected", "accepted_bad_checksum"), "failed timed run")
                            active.remove(mode)
                            failed[mode] = row["status"]
                            continue
                        samples = row["ns"]
                        if not n and fmt != "plain":
                            require(row.get("bad_checksum") == "rejected", "missing checksum probe")
                        require(row["sha256"] == expected["target_sha256"]
                                and len(samples) == (meta["iterations"] + 1 if n else 1)
                                and all(type(t) is int and t > 0 for t in samples), "invalid decode record")
                        if n:
                            times[mode].append(statistics.median(samples[1:]))
                for mode, samples in times.items():
                    result = dict(case=case, format=fmt, mode=mode, status=failed.get(mode, "ok"))
                    if samples:
                        elapsed = statistics.median(samples)
                        ratios = [t / ref for t, ref in zip(samples, times["scalar"], strict=True)]
                        result.update(median_ns=elapsed, GB_per_s=info["target_bytes"] / elapsed,
                                      paired_vs_scalar=statistics.median(ratios))
                    records.append(result)
        require(not lines.readline(), "extra runs")
    with output.open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["case", "format", "mode", "status", "median_ns",
                                               "GB_per_s", "paired_vs_scalar"])
        writer.writeheader()
        writer.writerows(records)
    print(f"Verified {len(records)} results, {sum(r['status'] != 'ok' for r in records)} excluded")
    missing = set(MODES) - set(meta["modes"])
    if missing:
        print("Unmeasured:", ", ".join(sorted(missing)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", type=Path, help="recompute a collected series without running decoders")
    p.add_argument("--output", type=Path, required=True, help="new series directory or --check CSV file")
    p.add_argument("--bin", type=Path)
    p.add_argument("--root", type=Path, default=ROOT / "build/v02")
    p.add_argument("--cases", nargs="+", choices=inventory(), default=list(inventory()))
    p.add_argument("--formats", nargs="+", choices=AXES["formats"], default=AXES["formats"])
    p.add_argument("--rounds", type=int, default=5)
    p.add_argument("--iterations", type=int, default=3)
    p.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    p.add_argument("--zaza", action="store_true", help="include the optional Zig adapter")
    p.add_argument("--avx512", action="store_true")
    args = p.parse_args()
    if args.check:
        return check(args.check, args.output)
    if not args.bin or args.rounds < 1 or args.iterations < 1:
        p.error("need --bin and positive round and iteration counts")
    if args.cpu not in os.sched_getaffinity(0):
        p.error("choose an allowed CPU")
    os.sched_setaffinity(0, {args.cpu})
    if args.avx512 and not V4 <= set(Path("/proc/cpuinfo").read_text().split()):
        p.error("missing AVX-512 processor features")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    modes = [m for m in MODES if (m != "avx512" or args.avx512) and (m != "zaza" or args.zaza)]
    collect(args, modes)
    check(args.output, args.output / "summary.csv")


if __name__ == "__main__":
    main()
