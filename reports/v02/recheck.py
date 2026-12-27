#!/usr/bin/env python3
"""Rebuild the timing summaries and check all local evidence against its hashes."""
import csv
import hashlib
import io
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = HERE / "evidence"


def require(condition, why):
    if not condition:
        sys.exit(why)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unpack(archive, folder):
    folder.mkdir()
    with tarfile.open(archive, "r:gz") as tar:
        for entry in tar:
            parts = Path(entry.name).parts
            require(entry.isfile() and len(parts) == 2 and parts[0].replace("-", "_").isidentifier(),
                    "Unexpected evidence path")
            require(parts[1] in {"manifest.json", "complete", "runs.jsonl", "library.jsonl"},
                    "Unexpected file")
            tar.extract(entry, folder, filter="data")
    return sorted(folder.iterdir())


def check(base, *, progress=False):
    data = base / "evidence"
    checks = base / "checks"
    pins = {name: sha for sha, name in (line.split() for line in (base / "builds.sha256").read_text().splitlines())}
    require(set(pins) == {"scalar", "avx2", "avx512"}, "Wrong program roster")
    with (HERE / "checks/mutations.csv").open() as stream:
        for row in csv.DictReader(stream):
            require(row["result"] == "rejected", "Unexpected mutation outcome")
            if " -> " in row["change"]:
                before, after = row["change"].split(" -> ", 1)
                require(before != after, "Empty mutation")
    if base != HERE:
        sys.path.insert(0, str(ROOT / "benchmarks"))
        from matrix.common import inventory
        cases = inventory()
        seen = set()
        for file in sorted(checks.glob("matrix-*.csv")):
            with file.open() as stream:
                for row in csv.DictReader(stream):
                    key = row["case"], row["format"]
                    require(key not in seen, f"Duplicate matrix file check {key}")
                    seen.add(key)
                    ref = cases[row["case"]]
                    require(row["target_sha256"] == ref["target_sha256"]
                            and row["bytes"] == ref["target_bytes"]
                            and (row["format"] != "plain" or row["patch_sha256"] == ref["patch_sha256"])
                            and all(row[arch] == "pass" for arch in pins), f"Wrong output for {key}")
        require(seen == {(case, fmt) for case in cases for fmt in ("plain", "checked", "xdelta")},
                "The expected file suite includes 28 cases and three encodings")
        check_logs(checks, pins, progress)
        print(f"Verified {len(seen)} file checks per executable")
    for program, sha in pins.items():
        report = json.loads((checks / f"hold-{program}.json").read_text())
        require(report["candidate_sha256"] == sha and
                report["candidate_checks"] == {"ok": 48, "OutputTooSmall": 36, "ChecksumMismatch": 24},
                f"Holdout mismatch for {program}")
        with (checks / f"public-{program}.csv").open() as stream:
            public = list(csv.DictReader(stream))
        require(len(public) == 361 and all(x["candidate_sha256"] == sha and x["pass"] == "1" for x in public),
                f"Public fixture mismatch for {program}")
        require(sum(x["form"] == "native" and x["observed"] == "decode" for x in public) == 106,
                f"Unexpected accepted original count for {program}")
    if progress:
        check_progress(base, pins["scalar"])
        if base.name == "r3":
            return
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        cli = unpack(data / "cli.tar.gz", work / "cli")
        for folder in cli:
            meta = json.loads((folder / "manifest.json").read_text())
            require(meta["programs"]["rattle"] == pins["scalar"], "Unrecognized file decoder")
        csv_path = work / "cli.csv"
        proc = subprocess.run([sys.executable, "-B", ROOT / "benchmarks/check-report.py",
                               "--v02", *cli, "--csv", csv_path], text=True, capture_output=True)
        require(not proc.returncode, proc.stderr)
        require(csv_path.read_text() == (data / "cli-summary.csv").read_text(), "File timing mismatch")
        require(proc.stdout == (data / "cli-coverage.txt").read_text(), "Coverage summary mismatch")
        print(proc.stdout.splitlines()[0])
        print("See cli-coverage.txt for missing comparisons and refused patches.")
        if base == HERE:
            check_library(work)
        elif not progress:
            check_tables(base, csv_path, cases)
        else:
            with csv_path.open() as stream:
                records = list(csv.DictReader(stream))
            expected = {(name, "checked", policy, "tmpfs", "warm", program)
                        for name in cases if name.startswith("inputs/")
                        for policy in ("allowed", "off")
                        for program in ("rattle", "lotlab-rust", "xdelta3", "hpatchz")}
            expected.update((name, "plain", "allowed", "disk", "cold", program)
                            for name in ("pairs/go", "pairs/linux6")
                            for program in ("rattle", "lotlab-rust"))
            keys = ("case", "format", "pages", "storage", "cache", "program")
            require({tuple(r[k] for k in keys) for r in records} == expected
                    and len(records) == len(expected) and all(r["status"] == "ok"
                    and r["affinity"] == "normal"
                    and int(r["rounds"]) == (5 if r["cache"] == "warm" else 3) for r in records),
                    "Unexpected checked or cold series")
    if not progress:
        check_short(data / "short", pins)


def check_logs(checks, pins, progress):
    """Check recorded counts. Replaying the full tests still requires the binaries."""
    proof = (checks / "proof-and-cli.txt").read_text().splitlines()
    for line in ("Passed 58 checksummed file and error-order checks",
                 "Passed 11488 single-bit changes ", "788 file checks passed"):
        require(sum(x.startswith(line) for x in proof) == len(pins), f"Missing test result: {line}")
    if progress:
        current = checks.parent.name == "r4"
        file_count = 45 if current else 33
        files = (checks / "files.txt").read_text().splitlines()
        for name in pins:
            require(f"{name} passed {file_count} block, pipeline and error checks on up to 3 CPUs" in files,
                    f"Missing block tests for {name}")
        for expected in ("Passed 19 dense window checks", "Passed 62 file boundary checks",
                         "65 GiB: preserved previous file when one byte short, verified 69,793,218,560 streamed bytes."):
            require(sum(x.startswith(expected) for x in files) == len(pins), f"Missing checks: {expected}")
        mutants = (checks / "mutations.txt").read_text().splitlines()
        require(sum(x.startswith("rejected ") for x in mutants) == (17 if current else 16) and
                (not current or "rejected lost suffix in file tests" in mutants) and
                any(x.startswith("rejected stripes error: .history_span.") for x in mutants),
                "Unexpected mutation results")
    else:
        check_r2_logs(checks, pins)
    random = (checks / "random.txt").read_text()
    require(random.count("12288 candidate checks passed") == random.count("256 distinct random opcodes") == 8,
            "Incomplete random checks")
    require("Passed 28500 checks on 3 executables." in (checks / "package.txt").read_text(),
            "Missing extracted archive checks")


def check_r2_logs(checks, pins):
    mutations = (checks / "mutation-results.txt").read_text().splitlines()
    require(sum(x.startswith("rejected ") for x in mutations) == 15, "Incomplete mutation log")
    large = (checks / "large.txt").read_text().splitlines()
    ahead = (checks / "read-ahead.txt").read_text().splitlines()
    for name in pins:
        require(large.count(f"checking {name}") == 1 and
                f"{name} passed 12 read-ahead and fallback checks" in ahead, f"Missing {name} results")
    require(sum(x.endswith("verified 69,793,218,560 streamed bytes.") for x in large) == len(pins),
            "Missing 65 GiB test")


def check_tables(base, path, cases):
    """Recompute the R2 tables from checked measurements, including every loss."""
    with path.open() as stream:
        groups = {}
        for row in csv.DictReader(stream):
            require(row["status"] == "ok", "Unexpected exclusion in the R2 comparison")
            key = tuple(row[k] for k in ("case", "format", "pages", "affinity", "storage", "cache"))
            group = groups.setdefault(key, {})
            require(row["program"] not in group, f"Duplicate measurement for {key}")
            group[row["program"]] = row

    lines = (base / "README.md").read_text().splitlines()

    def match(label, fields):
        expected = "| " + " | ".join([label, *fields]) + " |"
        require(lines.count(expected) == 1, f"Expected table row {expected}")

    def win(group, fmt):
        rivals = {"lotlab-rust"}
        if fmt == "checked":
            rivals.update(("xdelta3", "hpatchz"))
        require(group.keys() == rivals | {"rattle"}, "Unexpected comparison group")
        return float(group["rattle"]["median_ms"]) < min(float(group[x]["median_ms"]) for x in rivals)

    with (DATA / "cli-summary.csv").open() as stream:
        cold = {(r["host"], r["case"]): r for r in csv.DictReader(stream)
                if r["cache"] == "cold" and r["program"] == "rattle"}
    for case, label in (("pairs/go", "Go"), ("pairs/linux6", "Linux 6")):
        group = groups[case, "plain", "allowed", "normal", "disk", "cold"]
        ours = group["rattle"]
        runs = (cold[ours["host"], case], ours, group["lotlab-rust"])
        match(label, [f"{float(r['median_ms']) / 1000:.2f} s" for r in runs])

    for label, prefix, storage, fmt in (
        ("20 patches, memory-backed output", "inputs/", "tmpfs", "plain"),
        ("20 patches, disk output", "inputs/", "disk", "plain"),
        ("Eight release updates, memory-backed output", "pairs/", "tmpfs", "plain"),
        ("20 checksummed patches, memory-backed output", "inputs/", "tmpfs", "checked"),
    ):
        names = [x for x in cases if x.startswith(prefix)]
        fields = []
        for pages in ("allowed", "off"):
            for cpu in ("normal", "single"):
                if fmt == "checked" and cpu == "single":
                    fields.append("Not timed")
                    continue
                wins = sum(win(groups[x, fmt, pages, cpu, storage, "warm"], fmt) for x in names)
                fields.append(f"{wins}/{len(names)}")
        match(label, fields)

    for label in ("curl", "FFmpeg", "PostgreSQL", "TensorFlow", "Go", "GCC", "Linux 5", "Linux 6"):
        case = "pairs/" + label.lower().replace(" ", "")
        group = groups[case, "plain", "allowed", "normal", "tmpfs", "warm"]
        runs = (group["rattle"], group["lotlab-rust"])
        fields = [f"{float(r[k]):,.0f}" for k in ("median_ms", "cpu_ms") for r in runs]
        fields.extend(f"{float(r['peak_rss_KiB']) / 1024:,.1f}" for r in runs)
        match(label, fields)

    with (DATA / "library-summary.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    for mode, label in (("scalar", "Scalar"), ("avx2", "AVX2"), ("avx512", "AVX-512"),
                        ("xdelta3", "xdelta3"), ("open-vcdiff", "Open-VCDIFF"),
                        ("hpatchz", "hpatchz"), ("retroarch", "RetroArch"),
                        ("zaza", "Zaza"), ("lotlab", "Lotlab"), ("oxidelta", "Oxidelta")):
        fields = []
        for fmt in ("plain", "checked"):
            subset = [r for r in rows if r["mode"] == mode and r["format"] == fmt]
            require({r["case"] for r in subset} == {c for c in cases if c.startswith("inputs/")}
                    and len(subset) == 20, f"Incomplete library results for {mode}/{fmt}")
            if all(r["status"] == "rejected" for r in subset):
                fields.append("Rejected")
            else:
                require(all(r["status"] == "ok" for r in subset), f"Partial results for {mode}/{fmt}")
                fields.append(f"{median(float(r['GB_per_s']) for r in subset):.2f}")
        match(label, fields)
    print("Verified R2 win counts, release timings, memory and library tables")


def check_progress(base, sha):
    """Check the frozen file runs before assembling a cross-patch summary."""
    from matrix.common import inventory
    from statistics import geometric_mean
    data = base / "evidence"
    required = {"small", "medium"}
    if base.name == "r4":
        required.update({"intel", "disk", "gcc", "linux5", "linux6"})
    require({d.name for d in data.iterdir() if d.is_dir()} == required, "Missing or unexpected paired series")
    groups = {}
    machine = {}
    release_times = {}
    for directory in sorted(data / name for name in required):
        subprocess.run([sys.executable, "-B", ROOT / "benchmarks/progress/run.py",
                        "--check", directory, "--sha256", sha], check=True, stdout=subprocess.DEVNULL)
        meta = json.loads((directory / "manifest.json").read_text())
        is_intel = directory.name == "intel"
        require(("12500H" if is_intel else "8945HS") in meta["model"]
                and meta["storage"] == ("disk" if directory.name == "disk" else "tmpfs")
                and meta["cpus"] == ([0, 1, 2] if is_intel else [6, 7, 8])
                and meta["single"] == meta["cpus"][0], "Unexpected paired machine or CPU mask")
        host = meta["host"]
        identity = [meta[x] for x in ("model", "kernel", "cpus", "single", "policy", "timer")]
        require(machine.setdefault(host, identity) == identity, "Changed host settings")
        require(meta["rounds"] == 4 and set(meta["pages"]) == {"off", "allowed"}
                and set(meta["affinity"]) == {"single", "normal"}, "Incomplete paired series")
        with (directory / "summary.csv").open() as f:
            for row in csv.DictReader(f):
                key = host, row["storage"], row["pages"], row["affinity"], row["program"]
                group = groups.setdefault(key, {})
                require(row["case"] not in group, "Duplicate case across paired series")
                group[row["case"]] = float(row["ratio_to_candidate"])
                if (row["case"].startswith("pairs/") and row["storage"] == "tmpfs"
                        and row["pages"] == "allowed" and row["affinity"] == "normal"):
                    release_times.setdefault(row["case"], {})[row["program"]] = row
    require(any("8945HS" in spec[0] for spec in machine.values()), "Missing AMD results")
    require(any(k[1] == "tmpfs" for k in groups), "Missing memory-backed results")
    known = set(inventory())
    small = {case for case in known if case.startswith("inputs/")}
    medium = {"pairs/" + n for n in ("curl", "postgresql", "ffmpeg", "tensorflow", "go")}
    report = io.StringIO()
    writer = csv.writer(report, lineterminator="\n")
    writer.writerow(["host", "storage", "pages", "affinity", "baseline", "suite",
                     "cases", "wins", "speed_ratio"])
    for key, times in sorted(groups.items()):
        host, storage, _, _, rival = key
        if rival == "candidate":
            continue
        expected = small
        if storage == "tmpfs" and "8945HS" in machine[host][0]:
            expected = small | medium if base.name == "r3" else known
        require(times.keys() == expected, f"Incomplete paired results for {key}")
        for label, suite in (("small", small), ("releases", expected - small), ("all", expected)):
            if not suite:
                continue
            ratios = [times[name] for name in sorted(suite)]
            writer.writerow([*key, label, len(ratios), sum(x > 1 for x in ratios),
                             f"{geometric_mean(ratios):.5f}"])
    require(report.getvalue() == (base / "scores.csv").read_text(), "Paired scores differ")
    print(f"Verified paired results on {len(machine)} host(s)")
    if base.name == "r4":
        check_r4_tables(base, machine, groups, release_times)


def check_r4_tables(base, machine, groups, release_times):
    from statistics import geometric_mean
    lines = (base / "README.md").read_text().splitlines()
    for host, storage, pages, affinity, baseline in groups:
        if baseline != "candidate":
            continue
        cpu = "three CPUs" if affinity == "normal" else "one CPU"
        hardware = "Intel" if "12500H" in machine[host][0] else "AMD"
        if storage == "disk":
            hardware += ", disk"
        fields = [f"{hardware}, {cpu}, pages {pages}"]
        for name in ("v1", "r2", "lotlab"):
            values = groups[host, storage, pages, affinity, name]
            ratios = [values[c] for c in sorted(values)]
            fields += [f"{geometric_mean(ratios):.3f}×", f"{sum(r > 1 for r in ratios)}/{len(ratios)}"]
        require("| " + " | ".join(fields) + " |" in lines, f"Wrong speed row for {fields[0]}")
    for name in ("curl", "FFmpeg", "PostgreSQL", "TensorFlow", "Go", "GCC", "Linux 5", "Linux 6"):
        runs = release_times["pairs/" + name.lower().replace(" ", "")]
        fields = [name]
        fields.extend(f"{float(runs[n]['median_ms']):,.1f}" for n in ("v1", "r2", "candidate", "lotlab"))
        fields.extend(f"{float(runs[n]['cpu_ms']):,.1f}" for n in ("candidate", "lotlab"))
        fields.append(f"{float(runs['candidate']['peak_rss_KiB']) / 1024:.1f}")
        require("| " + " | ".join(fields) + " |" in lines, f"Wrong release row for {name}")
    print("Verified R4 speed and release tables")


def check_library(work):
    groups = unpack(DATA / "library.tar.gz", work / "lib")
    combined = io.StringIO()
    writer = None
    for folder in groups:
        csv_path = work / (folder.name + ".csv")
        subprocess.run([sys.executable, "-B", ROOT / "benchmarks/library/run.py", "--check", folder,
                        "--output", csv_path], check=True, stdout=subprocess.DEVNULL)
        with csv_path.open() as stream:
            rows = csv.DictReader(stream)
            if writer is None:
                writer = csv.DictWriter(combined, fieldnames=["set", *rows.fieldnames], lineterminator="\n")
                writer.writeheader()
            for row in rows:
                writer.writerow({"set": folder.name} | row)
    require(combined.getvalue() == (DATA / "library-summary.csv").read_text(), "Library timing mismatch")
    print(f"Recomputed {len(groups)} in-process series")


def check_short(short, pins):
    manifest = json.loads((short / "manifest.json").read_text())
    require(manifest["programs"]["rattle"] == pins["scalar"] and manifest["rounds"] == 200 and
            digest(short / "runs.csv") == manifest["runs"], "Short-copy evidence mismatch")
    with (short / "runs.csv").open() as stream:
        samples = list(csv.DictReader(stream))
    require(len(samples) == 1200, "Missing short-copy observations")
    with (ROOT / "reports/expanded/inputs.csv").open() as stream:
        targets = {r["case"]: r["target_sha256"] for r in csv.DictReader(stream)}
    for case in ("pairs", "dense"):
        times = {}
        for program in ("rattle", "zaza", "retroarch"):
            values = [r for r in samples if r["case"] == case and r["program"] == program]
            require([int(r["round"]) for r in values] == list(range(1, 201)), "Round mismatch")
            require(all(r["output_sha256"] == targets[case] for r in values), "Wrong output digest")
            times[program] = [float(r["ms"]) for r in values]
        for rival in ("zaza", "retroarch"):
            wins = sum(a < b for a, b in zip(times["rattle"], times[rival], strict=True))
            print(f"{case} vs {rival}, {wins}/200 wins")


def check_demo(folder, release, scalar):
    """Check both passes against the published order, warmups and exact set of programs."""
    import math
    import random
    from matrix.common import rows
    from statistics import geometric_mean

    commands = list(rows(release / "demo/commands.csv"))
    pinned = {(r["suite"], r["name"]): r for r in rows(ROOT / "reports/rc1/programs.csv")}
    for r in commands:
        suite, name = r["suite"], r["program"]
        if name == "timer":
            require(r["sha256"] == json.loads((release / "short/manifest.json").read_text())["timer"],
                    "Go timer changed")
            continue
        ref = pinned[suite, "rattle" if name == "before" else name]
        sha = scalar if name == "rattle" else ref["sha256"]
        require((r["executable"], r["arguments"], r["sha256"]) == (ref["file"], ref["arguments"], sha),
                f"Unpinned demo command {name}")
    names = [r["program"] for r in commands if r["suite"] == "normal"]
    go_names = [r["program"] for r in commands if r["suite"] == "release"]
    require(names == ["rattle", "lotlab-rust", "xdelta3", "open-vcdiff", "xdelta-rs", "before"]
            and go_names == names[:4] + ["timer"], "Changed demo roster")
    cases = [r["case"] for r in rows(ROOT / "reports/expanded/inputs.csv")]
    samples = {}
    raw = iter(rows(folder / "twenty-runs.csv"))
    go = iter(rows(folder / "go.csv"))
    for series, inputs, seed, roster, rounds, stream in (
            (1, cases, 81221, names, 10, raw), (2, cases[::-1], 81222, names, 10, raw),
            (0, ["go"], 18044, go_names[:-1], 5, go)):
        rng = random.Random(seed)
        for case in inputs:
            for i in range(rounds + 1):
                order = roster.copy()
                rng.shuffle(order)
                for j, name in enumerate(order):
                    row = next(stream, None)
                    require(row and (int(row.get("series", 0)), row["case"], int(row["round"]),
                                      int(row["order"]), row["program"]) == (series, case, i, j, name),
                            f"Missing or displaced observation for {case}/{name}")
                    ms = float(row["ms"])
                    require(math.isfinite(ms) and ms > 0, "Invalid time")
                    if i:
                        samples.setdefault((case, name), []).append(ms)
    require(next(raw, None) is None and next(go, None) is None, "Extra demo records")
    summary = iter(rows(folder / "twenty-medians.csv"))
    ratios = {n: [] for n in names}
    for case in cases:
        for name in names:
            ms = median(samples[case, name])
            ratio = ms / median(samples[case, "rattle"])
            r = next(summary, None)
            require(r and (r["case"], r["program"], float(r["median_ms"]), float(r["ratio_to_r4"]))
                    == (case, name, ms, ratio), "Changed demo medians")
            ratios[name].append(ratio)
    require(next(summary, None) is None, "Extra medians")
    results = {n: (round(geometric_mean(v), 4), sum(x > 1 for x in v))
               for n, v in ratios.items() if n != "rattle"}
    times = [round(median(samples["go", n]), 1) for n in go_names[:-1]]
    print(folder.name, "relative speed and wins", results, "Go ms", times)


def check_field(folder, scalar):
    """Recompute the 31-configuration field from paired, within-group medians."""
    import random
    import runpy
    from matrix.common import rows
    from statistics import geometric_mean

    expected = list(rows(ROOT / "reports/expanded/inputs.csv"))
    require(list(rows(folder / "inputs.csv")) == expected, "Different field inputs")
    inventory = [r["case"] for r in expected]
    commands = list(rows(folder / "commands.csv"))
    # The original survey used 4 batches of 5 patches. The later groups used
    # one shuffle stream over the whole inventory and a longer pairs control.
    groups = {"broad": (49101, 5, 5), "other": (30811, 5, 5), "rust": (271226, 20, 20),
              "wide": (273281, 20, 20), "repeat": (274774, 200, 1)}
    require({r["group"] for r in commands} == set(groups), "Unexpected field groups")
    verify = runpy.run_path(str(ROOT / "benchmarks/check-report.py"))["check"]
    eligible = {case: {} for case in inventory}
    closest = {}
    identities = {}
    for group, (seed, rounds, batch) in groups.items():
        cases = ["pairs"] if group == "repeat" else inventory
        roster = [r for r in commands if r["group"] == group]
        names = [r["program"] for r in roster]
        if group in ("broad", "other"):
            original = list(rows(ROOT / f"reports/rc1/{group}-programs.csv"))
            require(names == [r["program"] for r in original], f"Wrong roster for {group}")
            for new, old in zip(roster, original, strict=True):
                require(new["arguments"] == old["arguments"], "Changed comparison arguments")
                if group == "broad" and new["program"] != "rattle":
                    require(new["sha256"] == old["sha256"], "Changed broad rival")
        elif group == "rust":
            require(names == ["rattle", "lotlab", "ladxhd", "lantern", "gow-files", "multigalaxy"],
                    "Changed Rust group")
        else:
            require(names == ["rattle", "lotlab", "retroarch", "zaza"], "Changed C and Zig group")
        for r in roster:
            key = "lotlab-rust" if r["program"] == "lotlab" else r["program"]
            identity = (r["sha256"], r["arguments"])
            require(identities.setdefault(key, identity) == identity, f"{key} changed between groups")
        require(identities["rattle"][0] == scalar, "Wrong Rattle executable")
        verify(folder, group, cases, names, rounds, field=True)
        table = {(r["case"], r["program"]): r for r in rows(folder / f"{group}-summary.csv")}
        records = iter(rows(folder / f"{group}-runs.csv"))
        for i, case in enumerate(cases):
            if i % batch == 0:
                rng = random.Random(seed + i)
            active = [n for n in names if table[case, n]["status"] == "ok"]
            times = {n: [] for n in active}
            for k in range(rounds + 1):
                order = active.copy()
                rng.shuffle(order)
                for j, name in enumerate(order):
                    r = next(records, None)
                    require(r and (r["case"], r["program"], int(r["round"]), int(r["order"]))
                            == (case, name, k, j), f"Changed field order for {group}/{case}")
                    times[name].append(float(r["ms"]))
            for name, values in times.items():
                info = table[case, name]
                require(float(info["warmup_ms"]) == values[0]
                        and float(info["p95_ms"]) == sorted(values[1:])[(95 * rounds - 1) // 100],
                        "Wrong field warmup or p95")
                if name == "rattle" or group == "repeat":
                    continue
                key = "lotlab-rust" if name == "lotlab" else name
                ours, theirs = median(times["rattle"][1:]), median(values[1:])
                ratio = theirs / ours
                result = ratio, key, group, ours, theirs
                closest[case] = min(closest.get(case, result), result)
                # A repeated control must beat Rattle only once to break a clean sweep.
                eligible[case][key] = min(ratio, eligible[case].get(key, ratio))
        require(next(records, None) is None, "Extra field rows")

    counts = {k: sum(k in v for v in eligible.values()) for k in identities if k != "rattle"}
    require(counts.pop("multigalaxy") == 0 and counts["vcdiff-decoder"] == 9,
            "Unexpected compatibility results")
    require(len(counts) == len({identities[k] for k in counts}) == 31
            and sum(n == 20 for n in counts.values()) == 30, "Different qualified field")
    for case, row in zip(inventory, rows(folder / "closest.csv"), strict=True):
        require(row["case"] == case and int(row["eligible_rivals"]) == len(eligible[case])
                and closest[case] == (float(row["speed_ratio"]), row["closest_rival"], row["group"],
                                      float(row["rattle_ms"]), float(row["other_ms"])),
                f"Wrong closest comparison for {case}")
    wins = sum(min(row.values()) > 1 for row in eligible.values())
    print(f"{wins}/20 lower medians, {len(counts)} eligible rival configurations, "
          f"{sum(counts.values())} verified rival and patch combinations")
    for name in ("zaza", "retroarch", "gow-files", "lantern", "ladxhd"):
        print(name, f"{geometric_mean(row[name] for row in eligible.values()):.3f}x")
    return wins


def check_release():
    from matrix.common import rows
    release = HERE / "release"
    pins = {name: sha for sha, name in (line.split() for line in (HERE / "r4/builds.sha256").read_text().splitlines())}
    recorded = (release / "SHA256SUMS").read_text().splitlines()
    files = sorted(p for p in release.rglob("*") if p.is_file()
                   and p not in (release / "README.md", release / "SHA256SUMS"))
    require(recorded == [f"{digest(p)}  {p.relative_to(release)}" for p in files],
            "Missing or changed release record")
    programs = {"scalar": "rattle-vcdiff", "avx2": "rattle-vcdiff-avx2", "avx512": "rattle-vcdiff-avx512"}
    require((release / "programs.sha256").read_text().splitlines()
            == [f"{pins[k]}  bin/{v}" for k, v in programs.items()], "Executable differs from R4")
    tests = (release / "verification.txt").read_text()
    require(tests.count("Passed 11488 single-bit changes") == 3
            and tests.count("passed 45 block, pipeline and error checks") == 3, "Incomplete verification")
    read_ahead = (release / "read-ahead.txt").read_text().splitlines()
    require(read_ahead == [f"rattle-vcdiff{suffix} passed 12 read-ahead and fallback checks"
                           for suffix in ("", "-avx2", "-avx512")], "Missing read-ahead tests")
    require("Passed 28500 checks on 3 executables." in (release / "package.txt").read_text(),
            "Incomplete release package checks")
    check_short(release / "short", pins)
    require(check_field(release / "field", pins["scalar"]) == 20, "Different field result")
    for name in ("demo", "replay"):
        check_demo(release / name, release, pins["scalar"])
    for name in ("disk", "releases"):
        subprocess.run([sys.executable, "-B", ROOT / "benchmarks/progress/run.py", "--check",
                        release / name, "--sha256", pins["scalar"]], check=True, stdout=subprocess.DEVNULL)
    with tempfile.TemporaryDirectory() as temp:
        for name, command in (("library", ["library/run.py", "--check", release / "library", "--output"]),
                              ("checked", ["check-report.py", "--v02", release / "checked", "--csv"])):
            summary = Path(temp) / (name + ".csv")
            subprocess.run([sys.executable, "-B", ROOT / "benchmarks" / command[0], *command[1:], summary],
                           check=True, stdout=subprocess.DEVNULL)
            require(summary.read_text() == (release / name / "summary.csv").read_text(),
                    f"Changed {name} timing summary")
    checked = json.loads((release / "checked/manifest.json").read_text())
    require(checked["programs"]["rattle"] == pins["scalar"], "Unpinned checksum comparison")
    library = list(rows(release / "library/summary.csv"))
    for name in pins:
        values = []
        for kind in ("plain", "checked"):
            speeds = [float(r["GB_per_s"]) for r in library if r["mode"] == name and r["format"] == kind]
            require(len(speeds) == 20, "Missing in-memory cases")
            values.append(round(median(speeds), 2))
        print(name, "median GB/s, plain and checked", values)


if __name__ == "__main__":
    for name, folder in (("R1", HERE), ("R2", HERE / "r2")):
        print(name)
        check(folder)
    for label in ("r3", "r4"):
        print(label.upper())
        check(HERE / label, progress=True)
    print("Linux 0.2.0")
    check_release()
