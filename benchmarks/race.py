#!/usr/bin/env python3
"""Compare file decoders on identical uncompressed patches. Run from the repo root."""

import argparse
import csv
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import random
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile

import compare

MIB = 1 << 20
CASES = ("small", "edits", "fixed", "overlap", "partial", "mixed", "large")


STRESS = ("scatter", "history", "literal", "dense", "pairs", "interior", "scatter-back")
REAL = {
    "sqlite": ("3490100.zip", "3500400.zip"),
    "sqlite-zip": ("3490100.zip", "3500400.zip"),
    "make": ("make-4.4.tar.gz", "make-4.4.1.tar.gz"),
    "make-old": ("make-4.3.tar.gz", "make-4.4.tar.gz"),
    "jq": ("jq-1.7.1", "jq-1.8.0"),
    "curl": ("curl-8.10.1.tar.gz", "curl-8.11.0.tar.gz"),
}
ARCHIVES = {
    "curl-8.11.0.tar.gz": "264537d90e58d2b09dddc50944baf3c38e7089151c8986715e2aaeaaf2b8118f",
    "curl-8.10.1.tar.gz": "d15ebab765d793e2e96db090f0e172d127859d78ca6f6391d7eafecfd894bbc0",
    "jq-1.8.0": "8926c33326111bcd67a47a970b5a5db933ef9194ad925994934c639c76a0605c",
    "jq-1.7.1": "5942c9b0934e510ee61eb3e30273f1b3fe2590df93933a93d7c58b81d19c8ff5",
    "make-4.3.tar.gz": "e05fdde47c5f7ca45cb697e973894ff4f5d79e13b750ed57d7b66d8defc78e19",
    "make-4.4.tar.gz": "581f4d4e872da74b3941c874215898a7d35802f03732bdccee1d4a7979105d18",
    "make-4.4.1.tar.gz": "dd16fb1d67bfab79a72f5e8390735c49e3e8e70b4945a15ab1f81ddb78658fb3",
    "3490100.zip": "6cebd1d8403fc58c30e93939b246f3e6e58d0765a5cd50546f16c00fd805d2c3",
    "3500400.zip": "1d3049dd0f830a025a53105fc79fd2ab9431aea99e137809d064d8ee8356b032",
}


def release(directory, version, case):
    path = directory / version
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVES[version]:
            raise ValueError(f"Unexpected archive {path}")
    if version.endswith(".tar.gz"):
        return gzip.decompress(path.read_bytes())
    if case in ("sqlite-zip", "jq"):
        return path.read_bytes()
    with zipfile.ZipFile(path) as archive:
        return archive.read(f"sqlite-amalgamation-{path.stem}/sqlite3.c")


def stress(case, source, patch):
    # One standard window, default code table, variable-length SELF copies.
    var = compare.varint
    size = {"pairs": MIB // 4, "dense": 0, "literal": 0}.get(case, 8 * MIB)
    data = random.Random(777).randbytes(size)
    source.write_bytes(data)
    addr = bytearray()
    literal = b""
    if case == "pairs":
        # Each default-table opcode emits two small operations. Both the
        # dictionary address and the two lengths change throughout the window.
        rng = random.Random(755)
        target, inst, literal = bytearray(), bytearray(), bytearray()
        for _ in range(49152):
            a, n = rng.randint(1, 4), rng.randint(4, 6)
            offset = rng.randrange(len(data) - n + 1)
            chunk = rng.randbytes(a)
            literal += chunk
            inst.append(163 + (a - 1) * 3 + n - 4)
            addr += var(offset)
            target += chunk + data[offset:offset + n]
    elif case in ("scatter", "scatter-back"):
        offsets = list(range(0, len(data), 512))
        random.Random(777).shuffle(offsets)
        inst = (b"\x13" + var(512)) * len(offsets)
        target = bytearray()
        for pos in offsets:
            addr += var(pos)
            target += data[pos:pos + 512]
        if case == "scatter-back":
            inst += b"\x13" + var(200) + b"\x02"
            addr += var(len(data) + len(target) - 351)
            literal = b"!"
            target += target[-351:-151] + literal
    elif case in ("history", "interior"):
        # Source bytes then two overlapping copies at different distances.
        target = bytearray(data[817:817 + 65536])
        inst = bytearray(b"\x13") + var(len(target))
        addr += var(817)
        for end, pos in [(4 * MIB, 31), (8 * MIB, 4 * MIB - 71)]:
            seed = target[pos:]
            n = end - len(target)
            inst += b"\x13" + var(n)
            addr += var(len(data) + pos)
            target += (seed * math.ceil(n / len(seed)))[:n]
        if case == "interior":
            inst += b"\x02"
            literal = b"."
            target += literal
    elif case == "literal":
        target = literal = random.Random(987).randbytes(8 * MIB)
        inst = b"\x01" + var(len(target))
    else:
        # 98,304 four-byte ADDs exercise the instruction and write paths.
        target = literal = random.Random(999).randbytes(384 * 1024)
        inst = b"\x05" * (len(target) // 4)
    body = var(len(target)) + b"\0" + var(len(literal)) + var(len(inst)) + var(len(addr)) + literal + inst + addr
    prefix = b"\1" + var(len(data)) + b"\0" if data else b"\0"
    patch.write_bytes(b"\xd6\xc3\xc4\0\0" + prefix + var(len(body)) + body)
    return target


def fixture(case, source, patch, archive_dir=None):
    if case in STRESS:
        return stress(case, source, patch)
    size = {"small": MIB, "large": 32 * MIB}.get(case, 8 * MIB)
    if case in ("small", "edits", "large"):
        return compare.edits(size, source, patch)
    if case == "overlap":
        return compare.overlap(size, source, patch)
    if case in REAL:
        before, after = REAL[case]
        source.write_bytes(release(archive_dir, before, case))
        target = release(archive_dir, after, case)
        return encode(source, patch, target)
    data = random.Random(3284).randbytes(size)
    source.write_bytes(data)
    if case == "partial":
        target = data[:256 * 1024]
    elif case == "fixed":
        target = bytearray(data)
        target[99::4096] = bytes(b ^ 169 for b in target[99::4096])
    elif case == "mixed":
        target = bytearray()
        pattern = random.Random(4580).randbytes(4096)
        for i in (0, 4, 2, 7, 6, 3, 1, 5):
            target += data[i * MIB:i * MIB + MIB // 2]
            target += pattern * 128
    else:
        raise ValueError(case)
    return encode(source, patch, target)


def encode(source, patch, target):
    edited = source.with_name("edited")
    edited.write_bytes(target)
    subprocess.run([compare.XDELTA, "-e", "-D", "-S", "none", "-A", "-n", "-s",
                    source, edited, patch], check=True, timeout=30)
    return target


START = time.time_ns()


def require_idle():
    log = os.environ.get("VCDIFF_LOAD_LOG")
    if not log:
        return
    log = Path(log)
    paused = log.with_name("paused")
    if (not log.read_text().splitlines()[-1].endswith(" ok")
            or time.time() - log.stat().st_mtime > 10
            or (paused.exists() and paused.stat().st_mtime_ns >= START)):
        raise SystemExit("Pause for system load. Discard the incomplete series.")


def probe(command, out, expected):
    out.unlink(missing_ok=True)
    try:
        p = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, timeout=15)
    except subprocess.TimeoutExpired:
        return "timeout"
    if p.returncode:
        message = p.stderr.decode(errors="replace").strip().replace("\n", " ")
        return f"exit {p.returncode} {message[:240]}"
    if not out.is_file() or out.stat().st_size != len(expected) or out.read_bytes() != expected:
        return "wrong output"
    return "ok"


def race(args, programs):
    args.output.mkdir(parents=True, exist_ok=False)
    rng = random.Random(args.seed)
    with (args.output / "runs.csv").open("w") as log, (args.output / "summary.csv").open("w") as report, \
            (args.output / "inputs.csv").open("w") as inputs:
        rows, summary, hashes = map(csv.writer, (log, report, inputs))
        rows.writerow(["case", "program", "round", "order", "ms", "rss_upper_KiB"])
        summary.writerow(["case", "program", "status", "samples", "warmup_ms", "median_ms", "p95_ms"])
        hashes.writerow(["case", "source_bytes", "patch_bytes", "target_bytes",
                         "source_sha256", "patch_sha256", "target_sha256"])
        for case in args.cases:
            require_idle()
            with tempfile.TemporaryDirectory() as tmp:
                src, patch, out = [Path(tmp) / s for s in ("src", "patch", "out")]
                expected = fixture(case, src, patch, args.archive_dir)
                with src.open("rb") as s, patch.open("rb") as p:
                    hashes.writerow([case, src.stat().st_size, patch.stat().st_size, len(expected),
                                     hashlib.file_digest(s, "sha256").hexdigest(),
                                     hashlib.file_digest(p, "sha256").hexdigest(),
                                     hashlib.sha256(expected).hexdigest()])
                commands = {}
                for name, argv in programs.items():
                    command = [part.format(source=src, patch=patch, output=out) for part in argv]
                    out.with_name(out.name + ".part").unlink(missing_ok=True)
                    status = probe(command, out, expected)
                    if status == "ok":
                        commands[name] = command
                    else:
                        summary.writerow([case, name, status, 0, "", "", ""])
                times = {name: [] for name in commands}
                for i in range(args.rounds + 1):
                    order = list(commands)
                    rng.shuffle(order)
                    for position, name in enumerate(order):
                        require_idle()
                        out.with_name(out.name + ".part").unlink(missing_ok=True)
                        ms, rss = compare.measure(commands[name], out, expected)
                        rows.writerow([case, name, i, position, ms, rss])
                        times[name].append(ms)
                require_idle()
                for name, values in times.items():
                    first, *samples = values
                    summary.writerow([case, name, "ok", len(samples), first,
                                      statistics.median(samples), sorted(samples)[math.ceil(.95 * len(samples)) - 1]])
                print(case, " ".join(f"{k}={statistics.median(v[1:]):.3f}" for k, v in times.items()),
                      file=sys.stderr, flush=True)
                for f in (log, report, inputs):
                    f.flush()
                del expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--programs", type=Path, required=True, help="JSON map of names to argument arrays")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--archive-dir", type=Path, help="Directory with the release archives")
    parser.add_argument("--cases", nargs="+", choices=CASES + STRESS + tuple(REAL), default=CASES)
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--seed", type=int, default=3284)
    args = parser.parse_args()
    if any(case in REAL for case in args.cases) and not args.archive_dir:
        parser.error("release cases require --archive-dir")
    if len(args.cases) != len(set(args.cases)):
        parser.error("each case can be run only once per series")
    if args.rounds < 1:
        parser.error("rounds must be positive")
    programs = json.loads(args.programs.read_text())
    if not programs or not isinstance(programs, dict):
        parser.error("provide at least one program")
    for name, argv in programs.items():
        if not isinstance(argv, list) or not argv or not shutil.which(argv[0]):
            parser.error(f"bad command or missing executable for {name}")
        argv[0] = shutil.which(argv[0])
    os.environ.pop("XDELTA", None)
    os.environ["LC_ALL"] = "C"
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    signal.signal(signal.SIGALRM, compare.timeout)
    # Some command-line tools log progress even on successful runs.
    with open(os.devnull, "w") as quiet:
        os.dup2(quiet.fileno(), 1)
    race(args, programs)


if __name__ == "__main__":
    main()
