#!/usr/bin/env python3
"""Confirm wall, CPU and resident memory costs with identical process limits."""
import argparse
import csv
import json
import os
from pathlib import Path
import random
import signal
import subprocess
import tempfile

import race


def measure(command, helper):
    with subprocess.Popen([helper, *command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          start_new_session=True, text=True) as proc:
        try:
            stdout, _ = proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            raise
    if proc.returncode or len(stdout.split()) != 6:
        raise RuntimeError(f"Failed to measure {command}")
    return stdout.split()


def run(args):
    if args.pages:
        programs = {mode: [str(args.pages), "{source}", "{output}", mode]
                    for mode in ("flat", "zeroed", "reserved", "padded", "grown")}
    else:
        programs = json.loads(args.programs.read_text())
    available = os.sched_getaffinity(0)
    single = {min(available)}
    rng = random.Random(args.seed)
    with args.output.open("x") as log, tempfile.TemporaryDirectory(dir=args.work_dir) as work:
        src, patch, out = [Path(work) / f for f in ("src", "delta", "out")]
        if args.pages:
            # A file copy with a second buffer, no patch or decoder involved.
            expected = race.release(args.archive_dir, race.REAL[args.case][0], args.case)
            src.write_bytes(expected)
        else:
            expected = race.fixture(args.case, src, patch, args.archive_dir)
        rows = csv.writer(log, lineterminator="\n")
        rows.writerow(["cpus", "cache", "round", "order", "program", "ms", "user_ms", "sys_ms",
                       "rss_KiB", "minor_faults", "major_faults"])
        commands = {k: [v.format(source=src, patch=patch, output=out) for v in argv]
                    for k, argv in programs.items()}
        inputs = [src] if args.pages else [src, patch]
        if args.plan_control:
            # An empty VCD_TARGET window forces the existing decoder to decline
            # planning immediately. Keep this changed input out of direct races.
            control = patch.with_name("control")
            original = patch.read_bytes()
            if original[:5] != bytes.fromhex("d6c3c40000"):
                raise ValueError("expected a plain version-0 patch")
            empty = bytes.fromhex("02 00 00 05 00 00 00 00 00")
            control.write_bytes(original[:5] + empty + original[5:])
            commands["rattle-plan-control"] = [
                v.format(source=src, patch=control, output=out) for v in programs["rattle"]
            ]
            inputs.append(control)
        for path in inputs:
            with path.open("rb") as f:
                os.fsync(f.fileno())
        for i in range(args.rounds + 1):
            groups = [("single", single)] if args.pages else [("default", available)]
            if not args.evict and not args.pages:
                groups.append(("single", single))
            rng.shuffle(groups)
            for mode, affinity in groups:
                os.sched_setaffinity(0, affinity)
                order = list(commands)
                rng.shuffle(order)
                for pos, name in enumerate(order):
                    race.require_idle()
                    out.unlink(missing_ok=True)
                    out.with_name(out.name + ".part").unlink(missing_ok=True)
                    if args.evict:
                        # A hint for these two private files only. No global cache flush.
                        for path in inputs:
                            with path.open("rb") as f:
                                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
                    stats = measure(commands[name], args.helper)
                    if not out.is_file() or out.read_bytes() != expected:
                        raise RuntimeError(f"{name} returned incorrect bytes in round {i}")
                    rows.writerow([mode, "evict-hint" if args.evict else "warm", i, pos, name, *stats])
                log.flush()
        race.require_idle()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--programs", type=Path)
    modes.add_argument("--pages", type=Path, help="run only the one-CPU file copy experiment")
    for arg in ("archive-dir", "work-dir", "helper", "output"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--rounds", type=int, default=30)
    parser.add_argument("--case", choices=("make", "curl"), default="make")
    parser.add_argument("--plan-control", action="store_true",
                        help="also run rattle on a modified patch that skips file planning")
    parser.add_argument("--seed", type=int, default=37091)
    parser.add_argument("--evict", action="store_true")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    if args.pages and args.plan_control:
        parser.error("--plan-control needs --programs")
    os.environ.pop("XDELTA", None)
    os.environ["LC_ALL"] = "C"
    run(args)
