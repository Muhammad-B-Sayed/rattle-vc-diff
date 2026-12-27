#!/usr/bin/env python3
"""Run positive controls and require the v0.2 proofs to catch wrong answers."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CHANGES = {
    "checksum": [("adler32", "s2 + s1", "s2 + 1")],
    "format": [("window", "!= checksum_word(delta)", "== checksum_word(delta)")],
    "decoder": [("put", "return end + n;", "return end + 8;"),
                ("delta", "!= format::checksum_word(delta)", "== format::checksum_word(delta)")],
    "files/layout": [("packed", "(entry - 1) as usize", "entry as usize")],
    "stripes": [("pack", "Some(start * 65536 + count)", "Some(count * 65536 + start)"),
                ("step", "if n > size - end", "if n >= size - end"),
                ("chunk", "left: n - count", "left: n"),
                ("history_span", "distance.saturating_sub(live).min(count)", "count")],
    "schedule": [("frame", "let header = prefix.len() - rest.len();", "let header = prefix.len();"),
                 ("lead", "pad.max(end.saturating_sub", "pad.min(end.saturating_sub"),
                 ("split", "size = next;", "size = next.min(1);"),
                 ("group", "bytes = bytes.checked_add(j.size)?;", "bytes = bytes.checked_add(0)?;"),
                 ("overlap", "(lo - start, end.min(hi)", "(lo, end.min(hi)")],
}


def verify(label, expect=None):
    result = subprocess.run(["nice", "-n", "15", "ionice", "-c", "3", "bazel",
                             "--host_jvm_args=-XX:ActiveProcessorCount=2", "build",
                             "--jobs=1", "--local_resources=cpu=1", label], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if expect is None and result.returncode == 0:
        print("positive", label.rsplit(":", 1)[-1], flush=True)
        return
    if expect and result.returncode and re.search(expect, result.stdout):
        print("rejected", label.rsplit(":", 1)[-1], expect, flush=True)
        return
    print(result.stdout[-3500:], file=sys.stderr)
    sys.exit(f"{label} did not produce the expected proof outcome, expected {expect or 'success'}")


def change(original, before, after):
    if original.count(before) != 1:
        sys.exit(f"expected exactly one occurrence of {before!r}")
    return original.replace(before, after)


def check_queue(work):
    # The theorem for a copy range cannot prove which list the CLI uses.
    # A broken caller should build successfully and fail the byte checks.
    folder = work / "file_trial"
    shutil.copytree(ROOT / "cli", folder)
    # Mirror the private CLI -> files -> layout dependency chain. Keep
    # visibility in the real checkout unchanged.
    shutil.copytree(ROOT / "files", folder / "files")
    base = f"//{folder.relative_to(ROOT)}"
    for sub, refs in (("", ("//files",)), ("files", ("//cli:__pkg__", "//files/layout")),
                      ("files/layout", ("//files:__pkg__",))):
        build = folder / sub / "BUILD.bazel"
        text = build.read_text()
        for ref in refs:
            replacement = base + (":__pkg__" if ref.startswith("//cli") else ref[1:])
            text = change(text, f'"{ref}"', f'"{replacement}"')
        build.write_text(text)
    label = f"{base}:rattle_vcdiff"
    program = ROOT / "bazel-bin" / folder.relative_to(ROOT) / "rattle_vcdiff"
    test = [sys.executable, "-B", ROOT / "scripts/check-checked-windows.py", "--candidate", program]
    verify(label)
    subprocess.run(test, cwd=ROOT, check=True)
    path = folder / "src/scatter.rt"
    path.write_text(change(path.read_text(), "if job.checked && (body.len() < 4",
                           "if !job.checked && (body.len() < 4"))
    verify(label)
    result = subprocess.run(test, cwd=ROOT, text=True, capture_output=True)
    if result.returncode != 1 or "expected ChecksumMismatch" not in result.stderr:
        sys.exit(f"wrong runtime mutation outcome: {result.stderr[-500:]}")
    print("rejected unchecked scatter result in file tests", flush=True)

    # The file executor must emit independent operations after a repeat.
    path.write_bytes((ROOT / "cli/src/scatter.rt").read_bytes())
    file = folder / "files/src/lib.rt"
    file.write_text(change(file.read_text(), "gather(src, out, w, suffix, buf, false)?;",
                          "gather(src, out, w, &suffix[..0], buf, false)?;"))
    verify(label)
    blocks = [sys.executable, "-B", ROOT / "scripts/check-blocks.py", "--candidate", program]
    result = subprocess.run(blocks, cwd=ROOT, text=True, capture_output=True)
    if result.returncode != 1 or "block check" not in result.stderr or "exit 0" not in result.stderr:
        sys.exit(f"wrong suffix mutation outcome: {result.stderr[-500:]}")
    print("rejected lost suffix in file tests", flush=True)


def exercise(work):
    for directory, edits in CHANGES.items():
        name = Path(directory).name
        copy = work / name
        shutil.copytree(ROOT / directory, copy, ignore=shutil.ignore_patterns("fast", "check"))
        label = f"//{copy.relative_to(ROOT)}:{name}"
        verify(label)
        file = copy / "src/lib.rt"
        original = file.read_text()
        for function, before, after in edits:
            file.write_text(change(original, before, after))
            if function == "frame":
                # This obligation has an explicit proof. Its failure is reported
                # at the named AnTT proof rather than at the Rattle source.
                verify(label, r"grind_qf. finds no proof[^\n]*\n[^\n]*schedule/proofs/Lib.antt")
            else:
                verify(label, rf"error: .{function}. has goals that its tactic doesn't prove")
        file.write_text(original)

    check_queue(work)
    spec = work / "Window.antt"
    original = (ROOT / "format/specs/Window.antt").read_text()
    for test in ("positive", "negative"):
        spec.write_text(original if test == "positive" else change(
            original, "Err Error.ChecksumMismatch", "Err Error.InvalidWindowBounds"))
        label = subprocess.check_output([sys.executable, "-B", ROOT / "scripts/check-format-spec.py",
                                         "--spec", spec, "--generate-only", work / test],
                                        cwd=ROOT, text=True).strip()
        verify(label, None if test == "positive" else r"fixture[0-9]+")


if __name__ == "__main__":
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="negative_") as tmp:
        exercise(Path(tmp))
