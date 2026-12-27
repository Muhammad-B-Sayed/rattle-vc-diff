#!/usr/bin/env python3
"""Exercise target history across buffer boundaries and ordered file writes."""
import argparse
import hashlib
import os
from pathlib import Path
import random
import resource
import signal
import subprocess
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import build_window, encode_varint as var

MIB = 1 << 20
MAGIC = bytes.fromhex("d6 c3 c4 00 00")
KEEP = b"old destination"
ORDINARY = [sys.executable, "-B", ROOT / "benchmarks/no-huge-pages.py"]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def block_window(source, number, literal, boundary, broken=False):
    # Cross the cut during an ADD, a dictionary COPY and a repeating COPY.
    # Use a different history in each window so a wrong file base is visible.
    start = 37 * number
    prefix = source[start:start + 4] * 8192
    data = random.Random(8729 + number).randbytes(literal)
    codes = bytearray(b"\x14" * 8192 + b"\x01" + var(literal))
    addresses = bytearray(var(start) * 8192)
    answer = bytearray(prefix + data)

    def copy(at, n):
        codes.extend(b"\x13" + var(n))
        addresses.extend(var(at))
        if at < len(source):
            part = source[at:at+n]
            assert len(part) == n
        else:
            seed = answer[at - len(source):]
            part = (seed * (n // len(seed) + 1))[:n]
        answer.extend(part)

    copy(17, boundary - len(answer) % boundary + 37)
    copy(len(source) + len(answer) - 53, boundary + 271)
    copy(len(source) + 13, 518)
    copy(8189, 16382)
    copy(len(source) + len(answer) - 1, 6 * MIB + 323 - len(answer))
    if broken:
        codes.extend(b"\x14")
        addresses.extend(var(len(source) + len(answer)))
    delta = build_window(win_ind=1, seg_len=len(source), seg_pos=0,
                         target_len=len(answer) + 4 * broken, data=data,
                         inst=bytes(codes), addr=bytes(addresses))
    return delta, answer


def planned(source, count):
    # Enough operations to select the file pipeline, with direct transfers,
    # long repeated data and ordinary windows alternating between both slots.
    windows, expected = [], hashlib.sha256()
    for i in range(count):
        length = 8 * MIB
        if i % 4 == 1:
            codes = b"\x13" + var(length)
            addrs = var(0)
            answer = source
        elif i % 4 == 2:
            codes = b"\x14\x13" + var(length - 4)
            addrs = var(i) + var(length)
            answer = source[i:i+4] * (length // 4)
        else:
            step = 1536
            take = 4096
            codes = (b"\x13" + var(step)) * take + b"\x13" + var(length - step * take)
            addrs = b"".join(var(i + step * j) for j in range(take)) + var(0)
            answer = source[i:i + step * take] + source[:length - step * take]
        expected.update(answer)
        windows.append(build_window(win_ind=1, seg_len=length, seg_pos=0,
                                    target_len=length, data=b"", inst=codes, addr=addrs))
    return MAGIC + b"".join(windows), expected.digest()


def limit_output():
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (9 * MIB, 9 * MIB))


def run(binary, work):
    source, patch, output = (work / name for name in ("source", "patch", "output"))
    data = random.Random(2031).randbytes(8 * MIB)
    source.write_bytes(data)
    # A comparable source size lets the file tool try independent windows.
    with source.open("r+b") as stream:
        stream.truncate(12 * MIB)
    cpus = sorted(os.sched_getaffinity(0))
    done = 0

    def check(n, pages, want, *, existing=False, error=False, io_failure=False):
        nonlocal done
        output.unlink(missing_ok=True)
        if existing:
            output.write_bytes(KEEP)
        command = ["taskset", "-c", ",".join(map(str, cpus[:n])), *pages,
                   binary, source, patch, output, str(128 * MIB)]
        p = subprocess.run(command, timeout=25, capture_output=True,
                           preexec_fn=limit_output if io_failure else None)
        if io_failure:
            ok = p.returncode == 3
        elif error:
            ok = (p.returncode == 1 and p.stderr == b"ERR:InvalidAddress\n"
                  and (output.read_bytes() == KEEP if existing else not output.exists()))
        else:
            ok = p.returncode == 0 and not p.stdout and not p.stderr and digest(output) == want
        if not ok:
            sys.exit(f"block check {done} failed, exit {p.returncode}, stderr {p.stderr[:100]!r}")
        done += 1

    for n in (1, 2):
        if n > len(cpus):
            continue
        for literal in (4096, 3 * MIB + 113):
            boundary = (MIB // 8 if literal > 3 * MIB else 1536 * 1024) // n
            windows, expected = [], hashlib.sha256()
            for i in range(3):
                body, answer = block_window(data, i, literal, boundary)
                windows.append(body)
                expected.update(answer)
            patch.write_bytes(MAGIC + b"".join(windows))
            for existing in (False, True):
                check(n, ORDINARY, expected.digest(), existing=existing)
            check(n, [], expected.digest())
            windows[-1], _ = block_window(data, 2, literal, boundary, True)
            patch.write_bytes(MAGIC + b"".join(windows))
            for existing in (False, True):
                check(n, ORDINARY, None, existing=existing, error=True)

    # A long backward copy can be followed by arbitrary operations that
    # do not read the target. A later backward copy changes that decision.
    for length in (32767, 32768, 32769, MIB + 81):
        seed = data[837:896]
        answer = seed + (seed * (length // len(seed) + 1))[:length]
        codes = b"\x13" + var(len(seed)) + b"\x13" + var(length)
        addresses = var(837) + var(len(data))
        # ADD and repeat a literal, RUN, two source reads and an empty ADD.
        codes += b"\x04\x13" + var(35) + b"\x00" + var(23)
        addresses += var(len(data) + len(answer))
        answer += b"end" + (b"end" * 12)[:35] + b"!" * 23
        for pos, count in ((437, 13), (3317, 65537)):
            codes += b"\x13" + var(count)
            addresses += var(pos)
            answer += data[pos:pos + count]
        codes += b"\x01\x00"
        for later in (False, True):
            if later:
                codes += b"\x13" + var(21)
                addresses += var(len(data) + 451)
                answer += answer[451:472]
            patch.write_bytes(MAGIC + build_window(
                win_ind=1, seg_len=len(data), seg_pos=0, target_len=len(answer),
                data=b"end!", inst=codes, addr=addresses))
            check(1, ORDINARY, hashlib.sha256(answer).digest(), existing=later)

    # A single instruction-heavy window takes the ordinary memory decoder.
    copies = MIB // 2
    expected_bytes = data[14:18] * copies
    for checksum in (None, zlib.adler32(expected_bytes)):
        patch.write_bytes(MAGIC + build_window(
            win_ind=1, seg_len=len(data), seg_pos=0, target_len=len(expected_bytes),
            data=b"", inst=b"\x14" * copies, addr=var(14) * copies, checksum=checksum))
        for existing in (False, True):
            check(1, ORDINARY, hashlib.sha256(expected_bytes).digest(), existing=existing)

    # At exactly twice the source size plus one, integer division still
    # admits the file. An existing output is opened write-only. It must
    # never be the history store for the bounded-block executor.
    with source.open("r+b") as stream:
        stream.truncate(32 * MIB)
    run = 131073
    seed = data[37:41]
    length = 16 * MIB
    expected = hashlib.sha256()
    repeated = seed * (length // 4)
    for _ in range(4):
        expected.update(repeated)
    expected.update(b"!")
    for use_back in (False, True):
        codes = b"\x14" * run + b"\x13" + var(length - 4 * run)
        # Force a queue flush while the output block still has spare space.
        addr = (var(37) + var(len(data)) * (run - 1) if use_back else var(37) * run)
        piece = build_window(win_ind=1, seg_len=len(data), seg_pos=0,
                             target_len=length, data=b"", inst=codes, addr=addr + var(len(data)))
        final = build_window(win_ind=0, seg_len=0, seg_pos=0, target_len=1,
                             data=b"!", inst=b"\x02", addr=b"")
        patch.write_bytes(MAGIC + piece * 4 + final)
        for existing in (False, True):
            check(1, ORDINARY, expected.digest(), existing=existing)

    with source.open("r+b") as stream:
        stream.truncate(160 * MIB)
    body, want = planned(data, 10)
    patch.write_bytes(body)
    for n in (1, 2, 3):
        if n <= len(cpus):
            check(n, [], want)
            check(n, ORDINARY, want, existing=True)
            check(n, [], None, io_failure=True)
    print(f"{binary.name} passed {done} block, pipeline and error checks on up to {min(3, len(cpus))} CPUs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        run(args.candidate.resolve(), Path(tmp))
