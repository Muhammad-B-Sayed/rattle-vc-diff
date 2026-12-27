#!/usr/bin/env python3
"""Count chunk crossings with a whole source starting at 0 and per-window output."""
import os
from pathlib import Path
import re
import subprocess
import sys

XD = Path(__file__).resolve().parents[2] / "build/references/xdelta3"
CHUNK = 511 * 4096
OP = re.compile(r"(ADD|RUN|CPY_\d+)\s+(\d+)(?:\s+([ST])@(\d+))?")


def crosses(start, size):
    return size > 0 and start // CHUNK != (start + size - 1) // CHUNK


def summarize(patch):
    line_count = writes = splits = start = target = pos = 0
    origin = {}
    with subprocess.Popen([XD, "printdelta", patch], text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as proc:
        for line in proc.stdout:
            if line.startswith("VCDIFF target window length:"):
                if pos != start + target:
                    raise ValueError("incomplete previous window")
                start, target = pos, int(line.split()[-1])
            elif re.match(r"\s+\d+\s+\d+\s", line):
                if int(line.split()[0]) != pos:
                    raise ValueError(line)
                line_count += 1
                for op, size, kind, addr in OP.findall(line):
                    n = int(size)
                    split = crosses(pos - start, n)
                    if op.startswith("CPY_"):
                        # printdelta reports absolute S offsets, window-relative T.
                        offset = int(addr)
                        split |= crosses(offset, n)
                        origin[kind] = origin.get(kind, 0) + 1
                    splits += split
                    writes += 1
                    pos += n
    if proc.returncode or not writes or pos != start + target:
        raise ValueError(f"failed to read all instructions in {patch}")
    print(patch, line_count, writes, origin.get("S", 0), origin.get("T", 0), splits, pos)


if __name__ == "__main__":
    os.environ.pop("XDELTA", None)
    print("patch codes instructions source_copies target_copies crossing output_bytes")
    for name in sys.argv[1:]:
        summarize(name)
