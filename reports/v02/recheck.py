#!/usr/bin/env python3
"""Rebuild the timing summaries and check all local evidence against its hashes."""
import csv
import hashlib
import io
import json
from pathlib import Path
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


def unpack(name, folder):
    folder.mkdir()
    with tarfile.open(DATA / name, "r:gz") as tar:
        for entry in tar:
            parts = Path(entry.name).parts
            require(entry.isfile() and len(parts) == 2 and parts[0].replace("-", "_").isidentifier(),
                    "Unexpected evidence path")
            require(parts[1] in {"manifest.json", "complete", "runs.jsonl", "library.jsonl"},
                    "Unexpected file")
            tar.extract(entry, folder, filter="data")
    return sorted(folder.iterdir())


def check():
    checks = HERE / "checks"
    pins = {name: sha for sha, name in (line.split() for line in (HERE / "builds.sha256").read_text().splitlines())}
    require(set(pins) == {"scalar", "avx2", "avx512"}, "Wrong program roster")
    with (checks / "mutations.csv").open() as stream:
        for row in csv.DictReader(stream):
            require(row["result"] == "rejected", "Unexpected mutation outcome")
            if " -> " in row["change"]:
                before, after = row["change"].split(" -> ", 1)
                require(before != after, "Empty mutation")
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
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        cli = unpack("cli.tar.gz", work / "cli")
        for folder in cli:
            meta = json.loads((folder / "manifest.json").read_text())
            require(meta["programs"]["rattle"] == pins["scalar"], "Unrecognized file decoder")
        csv_path = work / "cli.csv"
        proc = subprocess.run([sys.executable, "-B", ROOT / "benchmarks/check-report.py",
                               "--v02", *cli, "--csv", csv_path], text=True, capture_output=True)
        require(not proc.returncode, proc.stderr)
        require(csv_path.read_text() == (DATA / "cli-summary.csv").read_text(), "File timing mismatch")
        print(proc.stdout.splitlines()[0])
        print("See cli-coverage.txt for missing comparisons and refused patches.")
        groups = unpack("library.tar.gz", work / "lib")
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
    short = DATA / "short"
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


if __name__ == "__main__":
    check()
