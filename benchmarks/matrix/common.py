"""Fixed inputs and decoder commands for the Linux file matrix."""
import csv
import hashlib
import itertools
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"
AXES = {
    "formats": ("plain", "checked", "xdelta"),
    "pages": ("allowed", "off"),
    "affinity": ("single", "normal"),
    "storage": ("disk", "tmpfs"),
    "cache": ("warm", "cold"),
}
PROGRAMS = ("rattle", "lotlab-rust", "xdelta3", "open-vcdiff", "hpatchz", "hpatchz-mem")
STATS = ("ms", "user_ms", "sys_ms", "rss_KiB", "minor_faults", "major_faults",
         "thp_disabled", "sync_ms", "samples", "anon_KiB", "private_KiB")


def require(test, message):
    if not test:
        raise ValueError(message)


def normal_rejection(message):
    # time-one emits the native wait status. Signals, including the timer's
    # SIGKILL, must abort the series even during compatibility checks.
    match = re.search(r"Decoder wait status (\d{1,5})$", message)
    if not match:
        return False
    status = int(match[1])
    return 0 < status <= 65535 and os.WIFEXITED(status) and os.WEXITSTATUS(status) != 0


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def rows(path):
    with path.open(newline="") as f:
        yield from csv.DictReader(f)


def inventory():
    small = {"inputs/" + r["case"]: r for r in rows(REPORTS / "expanded/inputs.csv")}
    releases = {"pairs/" + r["update"]: r for r in rows(REPORTS / "rc1/file-checks.csv")}
    require(len(small) == 20 and len(releases) == 8, "wrong baseline inventory")
    return small | releases


def commands(comparison):
    # Reuse the published command lines, including the two hpatchz modes.
    pinned = {}
    for row in rows(REPORTS / "rc1/broad-programs.csv"):
        if row["program"] in PROGRAMS:
            pinned[row["program"]] = row["executable"], row["arguments"], row["sha256"]
    for row in rows(REPORTS / "rc1/programs.csv"):
        if row["suite"] == "release" and row["name"] in PROGRAMS[1:]:
            pinned[row["name"]] = row["file"], row["arguments"], row["sha256"]
    # The v0.1 Lotlab build used target-cpu=native and traps on Alder Lake.
    # Use one fixed build on both hosts, with identical sources and options
    # apart from target-cpu=x86-64-v3.
    pinned["lotlab-rust"] = ("lotlab-v3", pinned["lotlab-rust"][1],
                             "a946a9e60d08b395ac9a37a7099de10dd6e0d2d62a5857610ce7866290cdc78e")
    for name in PROGRAMS[1:]:
        file, args, sha = pinned[name]
        folder = "rust/bin" if name == "lotlab-rust" else "bin"
        yield name, comparison / folder / file, args.split(), sha


def cells(plan):
    for case, *axes in itertools.product(plan["cases"], *(plan[k] for k in AXES)):
        yield (case, *axes)


def order(cell, number, names):
    # A reproducible permutation per cell followed by balanced rotations.
    names = sorted(names, key=lambda n: hashlib.sha256("/".join((*cell, n)).encode()).digest())
    i = number % len(names)
    return names[i:] + names[:i]
