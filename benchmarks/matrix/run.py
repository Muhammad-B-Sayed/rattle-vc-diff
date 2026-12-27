#!/usr/bin/env python3
"""Run a serial Linux CLI comparison with checked inputs and output hashes."""
import argparse
import ctypes
import hashlib
import json
import mmap
import os
from pathlib import Path
import platform
import resource
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from matrix.common import AXES, PROGRAMS, ROOT, STATS, cells, commands, digest, inventory, normal_rejection, order, require
from matrix.prepare import checked_patch, integer

MINCORE = ctypes.CDLL(None, use_errno=True).mincore
MINCORE.argtypes = (ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p)
POLICY = Path("/sys/kernel/mm/transparent_hugepage/enabled")
START = time.time_ns()


def resident(f, length):
    if not length:
        return 0
    vector = (ctypes.c_ubyte * ((length + mmap.PAGESIZE - 1) // mmap.PAGESIZE))()
    with mmap.mmap(f.fileno(), length, access=mmap.ACCESS_COPY) as mapping:
        address = ctypes.addressof(ctypes.c_char.from_buffer(mapping))
        if MINCORE(address, length, vector):
            raise OSError(ctypes.get_errno(), "mincore")
    return sum(b & 1 for b in vector)


def cache_inputs(paths, mode):
    # Never evict the expected target, executable, or unrelated files.
    pages = total = 0
    for path in paths:
        with path.open("rb") as f:
            length = os.fstat(f.fileno()).st_size
            count = (length + mmap.PAGESIZE - 1) // mmap.PAGESIZE
            if mode == "cold":
                os.fsync(f.fileno())
                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            elif resident(f, length) != count:
                while f.read(1 << 20):
                    pass
            pages += resident(f, length)
            total += count
    require(pages == (0 if mode == "cold" else total),
            f"{mode} residency check failed: {pages}/{total} pages")
    return pages, total


def filesystem(path):
    source, kind = subprocess.check_output(
        ["findmnt", "-n", "-o", "SOURCE,FSTYPE", "-T", path], text=True).split()
    device = source.partition("[")[0]
    disks = []
    if device.startswith("/dev/"):
        devices = subprocess.check_output(["lsblk", "-rsno", "NAME,TYPE", device], text=True)
        disks = [line.split()[0] for line in devices.splitlines() if line.endswith(" disk")]
    return {"fs": kind, "disks": disks}


def guard():
    if log := os.getenv("VCDIFF_LOAD_LOG"):
        path = Path(log)
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size - 2048))
            lines = f.read().splitlines()
        require(lines and lines[-1].endswith(b" ok") and time.time() - path.stat().st_mtime < 10,
                "stale or busy load guard, discard this shard")
        paused = path.with_name("paused")
        require(not paused.exists() or paused.stat().st_mtime_ns < START, "interrupted benchmark")


def input_record(folder, fmt, expected):
    source, target = folder / "source", folder / "target"
    patch = folder / ("patch" if fmt == "plain" else fmt)
    record = {k + "_sha256": digest(p) for k, p in
              (("source", source), ("target", target), ("patch", patch))}
    for key in ("source", "target", "patch"):
        if key != "patch" or fmt == "plain":
            require(record[key + "_sha256"] == expected[key + "_sha256"], f"{folder}: wrong {key}")
    if fmt == "checked":
        require(digest(folder / "patch") == expected["patch_sha256"], "wrong original patch")
        expected_wire = hashlib.sha256()
        checked_patch(folder, expected_wire.update)
        require(record["patch_sha256"] == expected_wire.hexdigest(), "checked instructions changed")
    if fmt == "xdelta":
        with patch.open("rb") as wire:
            require(wire.read(5) == bytes.fromhex("d6c3c40004"), f"{patch}: wrong header")
            length = integer(wire)
            wire.seek(length, 1)
            count = 0
            while flag := wire.read(1):
                require(flag[0] in (4, 5, 6), f"{patch}: window without checksum")
                if flag[0] & 3:
                    integer(wire)
                    integer(wire)
                length = integer(wire)
                wire.seek(length, 1)
                count += 1
            require(count and wire.tell() == patch.stat().st_size, f"{patch}: invalid window lengths")
    record.update(source_bytes=source.stat().st_size, patch_bytes=patch.stat().st_size,
                  target_bytes=target.stat().st_size, storage=filesystem(folder))
    return record


def measure(args, cell, program, command, paths, directory, info):
    _, _, pages, affinity, _, cache = cell
    mask = args.cpus if affinity == "normal" else [args.cpu]
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        out = Path(tmp) / "output"
        argv = [token.format(**(paths | {"output": out})) for token in command]
        cmd = [args.helper, "--matrix", pages, "sample" if args.sampling else "time",
               out if args.fsync else "-", *argv]
        resident_pages, total = cache_inputs([paths["source"], paths["patch"]], cache)
        guard()
        try:
            os.sched_setaffinity(0, mask)
            require(os.sched_getaffinity(0) == set(mask), "could not set exact CPU mask")
            proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, cwd=tmp)
        finally:
            os.sched_setaffinity(0, args.cpus)
        guard()
        result = dict(program=program, resident=resident_pages, total=total)
        if proc.returncode:
            message = proc.stderr.decode(errors="replace").strip()[-512:]
            require(proc.returncode == 4, f"timer failed: {message}")
            require(normal_rejection(message), f"decoder signaled or timed out: {message}")
            return result | dict(status="decoder_error", error=message)
        if not out.is_file() or out.stat().st_size != info["target_bytes"]:
            return result | dict(status="wrong_size")
        actual = digest(out)
        if actual != info["target_sha256"]:
            return result | dict(status="wrong_output", sha256=actual)
        values = proc.stdout.split()
        require(len(values) == len(STATS), "rebuild benchmarks/time-one.c for --matrix")
        return result | dict(status="ok", sha256=actual) | {
            k: (float(v) if k.endswith("_ms") or k == "ms" else int(v)) for k, v in zip(STATS, values)
        }


def run(args, plan):
    expected = inventory()
    dirs = {"disk": args.disk_dir or args.root, "tmpfs": args.tmpfs_dir}
    mounts = {s: filesystem(dirs[s]) for s in args.storage}
    for s, mount in mounts.items():
        require((mount["fs"] == "tmpfs") == (s == "tmpfs"), f"wrong output filesystem for {s}")
    programs = {"rattle": [str(args.candidate), "{source}", "{patch}", "{output}"]}
    hashes = {"rattle": digest(args.candidate)}
    if args.sha256:
        require(hashes["rattle"] == args.sha256, "candidate differs from the frozen binary")
    for name, exe, argv, sha in commands(args.comparison):
        if name in args.programs:
            require(digest(exe) == sha, f"unpinned reference {name}")
            programs[name] = [str(exe), *argv]
            hashes[name] = sha
    helper = digest(args.helper)
    inputs = {}
    for case in args.cases:
        for fmt in args.formats:
            guard()
            inputs[case + "/" + fmt] = input_record(args.root / case, fmt, expected[case])
    model = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                 if line.startswith("model name"))
    meta = dict(version=2, plan=plan, cpus=args.cpus, pinned_cpu=args.cpu, arch=platform.machine(),
                cpu_model=model, kernel=platform.release(), policy=POLICY.read_text().strip(),
                host=hashlib.sha256(Path("/etc/machine-id").read_bytes()).hexdigest()[:16],
                mounts=mounts, inputs=inputs, programs=hashes, helper=helper, frozen=bool(args.sha256),
                build=args.build, page_size=mmap.PAGESIZE, nice=os.nice(0), started_ns=START)
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "manifest.json").write_text(json.dumps(meta, indent=2) + "\n")
    with (args.output / "runs.jsonl").open("x") as log:
        for cell in cells(plan):
            case, fmt, _, _, storage, _ = cell
            print(*cell, flush=True)
            info = inputs[case + "/" + fmt]
            folder = args.root / case
            paths = dict(source=folder / "source", patch=folder / ("patch" if fmt == "plain" else fmt))
            active = list(programs)
            # Round zero is the compatibility probe. Never drop a timed failure.
            for number in [*range(args.rounds + 1), -1]:
                args.sampling = number == -1
                for position, name in enumerate(order(cell, number, active)):
                    command = programs[name]
                    if name == "rattle" and case.startswith("pairs/"):
                        command = command + ["2147483648"]
                    row = measure(args, cell, name, command, paths, dirs[storage], info)
                    log.write(json.dumps(dict(cell=cell, round=number, order=position) | row) + "\n")
                    log.flush()
                    if row["status"] != "ok":
                        print(name, row["status"], row.get("error", ""), file=sys.stderr)
                        require(number == 0 and name != "rattle", f"{name}: failed {cell} round {number}")
                        active.remove(name)
    for name, command in programs.items():
        require(digest(Path(command[0])) == hashes[name], f"{name} changed during run")
    require(digest(args.helper) == helper and POLICY.read_text().strip() == meta["policy"],
            "helper or host THP policy changed")
    for key, info in inputs.items():
        case, fmt = key.rsplit("/", 1)
        require(input_record(args.root / case, fmt, expected[case]) == info, f"{key} changed during run")
    (args.output / "complete").write_text("".join(
        digest(args.output / name) + "\n" for name in ("manifest.json", "runs.jsonl")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("comparison", "candidate", "helper", "output"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--root", type=Path, default=ROOT / "build/v02")
    parser.add_argument("--disk-dir", type=Path)
    parser.add_argument("--tmpfs-dir", type=Path, default=Path("/dev/shm"))
    parser.add_argument("--sha256", help="predeclared candidate digest for a frozen run")
    parser.add_argument("--build", help="candidate revision, compiler and flags")
    parser.add_argument("--fsync", action="store_true")
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--cases", nargs="+", choices=inventory(), default=list(inventory()))
    parser.add_argument("--programs", nargs="+", choices=PROGRAMS, default=list(PROGRAMS))
    for key, values in AXES.items():
        parser.add_argument("--" + key, nargs="+", choices=values,
                            default=["warm"] if key == "cache" else list(values))
    args = parser.parse_args()
    for key in ("comparison", "candidate", "root", "helper", "tmpfs_dir", "disk_dir"):
        if getattr(args, key):
            setattr(args, key, getattr(args, key).resolve())
    args.cpus = sorted(os.sched_getaffinity(0))
    if args.cpu is None:
        args.cpu = args.cpus[0]
    require(args.cpu in args.cpus and args.rounds >= 1, "bad CPU or round count")
    require("normal" not in args.affinity or len(args.cpus) > 1, "normal mode needs multiple CPUs")
    require("rattle" in args.programs and len(args.programs) > 1, "need rattle and a rival")
    plan = {key: getattr(args, key) for key in ("cases", "programs", *AXES, "rounds", "fsync")}
    for key in ("cases", "programs", *AXES):
        require(len(plan[key]) == len(set(plan[key])), f"duplicate {key}")
    os.environ.pop("XDELTA", None)
    os.environ["LC_ALL"] = "C"
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    run(args, plan)


if __name__ == "__main__":
    main()
