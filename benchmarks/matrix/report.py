"""Recompute CLI matrix results from verified individual process records."""
from collections import Counter, defaultdict
import csv
import itertools
import json
import math
from pathlib import Path
import re
from statistics import median

from .common import AXES, PROGRAMS, STATS, cells, commands, digest, inventory, normal_rejection, order, require


def check_manifest(meta, cases):
    require(meta["version"] == 2 and meta["arch"] == "x86_64", "unexpected report version or CPU")
    p = meta["plan"]
    for k, allowed in {"cases": cases, "programs": PROGRAMS, **AXES}.items():
        require(p[k] and len(p[k]) == len(set(p[k])) and set(p[k]) <= set(allowed), f"bad {k}")
    require(type(p["rounds"]) is int and p["rounds"] > 0 and type(p["fsync"]) is bool, "bad rounds")
    require(set(meta["programs"]) == set(p["programs"]) and "rattle" in p["programs"]
            and len(p["programs"]) > 1, "wrong roster")
    for name, _, _, sha in commands(Path(".")):
        require(meta["programs"].get(name, sha) == sha, f"unpinned {name}")
    require(meta["pinned_cpu"] in meta["cpus"] and
            ("normal" not in p["affinity"] or len(set(meta["cpus"])) > 1), "wrong affinity")
    for storage in p["storage"]:
        mount = meta["mounts"][storage]
        require((mount["fs"] == "tmpfs") == (storage == "tmpfs"), "wrong output storage")
    require(set(meta["inputs"]) == {c + "/" + f for c in p["cases"] for f in p["formats"]},
            "incomplete inputs")
    for key, info in meta["inputs"].items():
        case, fmt = key.rsplit("/", 1)
        expected = cases[case]
        require(info["source_sha256"] == expected["source_sha256"]
                and info["target_sha256"] == expected["target_sha256"]
                and info["target_bytes"] == int(expected["target_bytes"])
                and info["patch_bytes"] > 0 and info["source_bytes"] >= 0
                and re.fullmatch("[a-f0-9]{64}", info["patch_sha256"])
                and (info["patch_sha256"] == expected["patch_sha256"]) == (fmt == "plain"),
                f"bad input for {key}")


def check_cell(meta, cell, lines):
    plan = meta["plan"]
    case, fmt, pages, _, _, cache = cell
    info = meta["inputs"][case + "/" + fmt]
    size = meta["page_size"]
    total = sum((info[k] + size - 1) // size for k in ("source_bytes", "patch_bytes"))
    active = list(plan["programs"])
    failed, timings, memory = {}, defaultdict(list), {}
    for number in [*range(plan["rounds"] + 1), -1]:
        for rank, name in enumerate(order(cell, number, active)):
            ident = f"{cell} {name} round {number}"
            line = next(lines, None)
            require(line is not None, f"{ident}: missing run")
            row = json.loads(line)
            require((row["cell"], row["program"], row["round"], row["order"]) ==
                    (list(cell), name, number, rank), f"{ident}: wrong or duplicate run")
            require(row["total"] == total and row["resident"] == (0 if cache == "cold" else total),
                    f"{ident}: invalid input residency")
            if row["status"] != "ok":
                if row["status"] == "decoder_error":
                    require(normal_rejection(row.get("error", "")), f"{ident}: decoder signaled or timed out")
                require(number == 0 and name != "rattle" and not set(STATS).intersection(row)
                        and row["status"] in ("decoder_error", "wrong_size", "wrong_output"),
                        f"{ident}: unexpected failure")
                failed[name] = row["status"] + " " + row.get("error", "").replace("\n", " ")
                active.remove(name)
                continue
            require(row["sha256"] == info["target_sha256"], f"{ident}: wrong target")
            require(all(math.isfinite(row[k]) and row[k] >= 0 for k in STATS)
                    and row["ms"] > 0 and row["thp_disabled"] == int(pages == "off")
                    and (row["sync_ms"] > 0) == plan["fsync"], f"{ident}: invalid measurement")
            if number == -1:
                memory[name] = row
            else:
                require(not any(row[k] for k in ("samples", "anon_KiB", "private_KiB")),
                        f"{ident}: memory polling in a timed run")
                if number:
                    timings[name].append(row)
    return timings, memory, failed


def summary(rows, reference, sampled):
    wall = [r["ms"] for r in rows]
    ours = [r["ms"] for r in reference]
    return dict(rounds=len(rows), median_ms=median(wall),
                p95_ms=sorted(wall)[math.ceil(.95 * len(wall)) - 1],
                cpu_ms=median(r["user_ms"] + r["sys_ms"] for r in rows),
                peak_rss_KiB=max(r["rss_KiB"] for r in rows),
                minor_faults=median(r["minor_faults"] for r in rows),
                major_faults=median(r["major_faults"] for r in rows),
                with_sync_ms=median(r["ms"] + r["sync_ms"] for r in rows),
                memory_samples=sampled["samples"],
                sampled_anon_KiB=sampled["anon_KiB"] if sampled["samples"] else "",
                sampled_private_KiB=sampled["private_KiB"] if sampled["samples"] else "",
                ratio_of_medians=median(wall) / median(ours),
                paired_median_ratio=median(t / o for t, o in zip(wall, ours, strict=True)),
                rattle_wins=sum(t > o for t, o in zip(wall, ours, strict=True)))


def nvme(mount):
    return mount["disks"] and all(d.startswith("nvme") for d in mount["disks"])


def check_reports(folders, strict=False, csv_path=None):
    cases = inventory()
    seen, issues = set(), Counter()
    inputs, hosts, records = {}, {}, []
    coverage = defaultdict(set)
    binaries = set()
    failed = Counter()
    for folder in folders:
        log = folder / "runs.jsonl"
        require((folder / "complete").read_text().splitlines() ==
                [digest(folder / "manifest.json"), digest(log)], f"incomplete shard {folder}")
        meta = json.loads((folder / "manifest.json").read_text())
        check_manifest(meta, cases)
        host, plan = meta["host"], meta["plan"]
        identity = tuple(meta[k] for k in ("cpu_model", "kernel", "cpus", "pinned_cpu", "helper", "policy"))
        require(hosts.setdefault(host, identity) == identity, f"{host}: changed host or CPU mask")
        binaries.add(meta["programs"]["rattle"])
        for key, info in meta["inputs"].items():
            require(inputs.setdefault(key, info["patch_sha256"]) == info["patch_sha256"],
                    f"{key}: patch differs between runs")
        if not meta["frozen"] or not meta["build"]:
            issues["missing predeclared binary hash or build description"] += 1
        if "[never]" in meta["policy"]:
            issues["host policy forbids THP"] += 1
        with log.open() as lines:
            for cell in cells(plan):
                case, fmt, pages, affinity, storage, cache = cell
                key = (host, cell, plan["fsync"])
                require(key not in seen, f"duplicate shard {key}")
                seen.add(key)
                timings, memory, failures = check_cell(meta, cell, lines)
                for name in plan["programs"]:
                    row = dict(host=host, case=case, format=fmt, pages=pages, affinity=affinity,
                               storage=storage, cache=cache, fsync=plan["fsync"], program=name,
                               status=failures.get(name, "ok"))
                    if name in timings:
                        row.update(summary(timings[name], timings["rattle"], memory[name]))
                    else:
                        failed[name, fmt, failures[name]] += 1
                    records.append(row)
                required = set(PROGRAMS)
                if fmt != "plain":
                    # Google has no version-zero xdelta3 checksum support.
                    required.remove("open-vcdiff")
                if any(not reason.startswith("decoder_error") or "Decoder wait status 256" not in reason
                       for reason in failures.values()):
                    issues["abnormal reference failure"] += 1
                elif not required <= timings.keys() or set(plan["programs"]) != set(PROGRAMS):
                    issues["missing required comparisons"] += 1
                elif case.startswith("pairs/") and any(not memory[n]["samples"] for n in required):
                    issues["missing release memory samples"] += 1
                elif plan["rounds"] < 5:
                    issues["fewer than five paired rounds"] += 1
                elif cache == "cold" and not (nvme(meta["inputs"][case + "/" + fmt]["storage"])
                                              and nvme(meta["mounts"][storage])):
                    issues["cold run without NVMe inputs and output"] += 1
                elif not plan["fsync"]:
                    coverage[host].add(cell)
    require(len(binaries) == 1, "candidate changed across shards")
    if len(hosts) < 2 or len({identity[0] for identity in hosts.values()}) < 2:
        issues["need two Linux hosts with distinct CPU models"] += 1
    for host in hosts:
        for fmt, pages, affinity, storage in itertools.product(
                AXES["formats"], AXES["pages"], AXES["affinity"], AXES["storage"]):
            count = sum((c, fmt, pages, affinity, storage, "warm") in coverage[host] for c in cases)
            if count < len(cases):
                issues[f"{host}: below strict coverage for warm {fmt}/{pages}/{affinity}/{storage}"] += len(cases) - count
        for case in ("pairs/go", "pairs/linux6"):
            if (case, "plain", "allowed", "normal", "disk", "cold") not in coverage[host]:
                issues[f"{host}: below strict coverage for cold NVMe {case}"] += 1
    if csv_path:
        keys = list(dict.fromkeys(k for row in records for k in row))
        with csv_path.open("x", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            writer.writerows(records)
    print(f"Verified {len(seen)} cells on {len(hosts)} host(s), {sum(failed.values())} excluded compatibility probes")
    for failure, count in sorted(failed.items()):
        print("probe", count, *failure)
    for reason, count in sorted(issues.items()):
        print("gap", count, reason)
    print("Coverage incomplete" if issues else "CLI coverage complete")
    require(not strict or not issues, "incomplete v02 CLI evidence")
    return records
