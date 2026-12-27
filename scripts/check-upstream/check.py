#!/usr/bin/env python3
"""Replay positive standard-format examples from the two pinned source archives."""

import argparse
import ast
import csv
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import tarfile


ROOT = Path(__file__).resolve().parents[2]
REF = ROOT / "build/references"
CANDIDATES = ("scalar", "avx2", "avx512")
XD = "3422850e9f60639e9bc4c70d081430967550ad1d"
GOOGLE = "868f459a8d815125c2457f8c74b12493853100f9"
PINS = {
    XD: ("jmacd/xdelta", "0ea04dfdc0998ad781e268ae69a5cc829b0d89e28905575601ebb977b0af2aa5"),
    GOOGLE: ("google/open-vcdiff", "988c42c9f74243f2afd8951493ddc501b25cac0f90165d3f60abb0615551f273"),
}


@dataclass(frozen=True)
class Example:
    name: str
    reference: str
    source: bytes
    target: bytes
    patch: bytes = b""
    options: tuple = ()


def upstream(folder, commit, files):
    repo, digest = PINS[commit]
    archive = folder / f"{commit}.tar.gz"
    if archive.stat().st_size > 2_000_000 or sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Unexpected source archive: {archive}")
    # Read just the specified fixture files. No extraction or upstream code execution.
    prefix = f"{repo.split('/')[1]}-{commit}/"
    with tarfile.open(archive, "r:gz") as tar:
        return [tar.extractfile(prefix + name).read() for name in files]


def string(text, name):
    # These fixtures use adjacent ASCII C string literals with simple escapes.
    rhs = re.search(re.escape(name) + r'\[\]\s*=\s*((?:"(?:\\.|[^"\\])*"\s*)+);', text)
    return ast.literal_eval("(" + rhs[1] + ")").encode("ascii")


def array(text, name, constants=None):
    body = re.search(re.escape(name) + r"\[\]\s*=\s*\{(.*?)\};", text, re.S)[1]
    body = re.sub(r"//[^\n]*", "", body)
    body = re.sub(r"'(?:\\.|[^'])'", lambda m: str(ord(ast.literal_eval(m[0]))), body)
    constants = constants or {}
    tokens = (s.strip() for s in body.split(","))
    return bytes(constants[t] if t in constants else int(t, 0) for t in tokens if t)


def xdelta(folder):
    tests, smoke = upstream(folder, XD, ["xdelta3/xdelta3-test.h", "xdelta3/testing/lib_smoke.c"])
    tests = tests.decode()
    block = tests.split("static int test_decode_empty_sections(")[1].split("\n}")[0]
    first = array(block, "bytes")[:1]
    # The three CHECKs compare the outputs to 'a', 'a' and "aa" respectively.
    for name, src, target, line in (("add_delta", b"", b"a", 3832),
                                    ("copy_delta", first, b"a", 3837),
                                    ("multi_delta", first, b"aa", 3842)):
        yield Example(name, f"xdelta3/xdelta3-test.h#L{line}", src, target, array(block, name))

    # These two API tests specify source and target rather than a fixed patch.
    # sizeof(test_text) includes the C terminator.
    source = string(tests, "test_text") + b"\0"
    yield Example("test_in_memory", "xdelta3/xdelta3-test.h#L3921", source,
                  source[:128] + bytes(16) + source[144:])
    if b"target[i] = (uint8_t)(255 - i);" not in smoke:
        raise ValueError("unrecognized lib_smoke fixture")
    source = bytes((7 * i + 3) % 256 for i in range(4096))
    target = source[:1000] + bytes((255 - i) % 256 for i in range(1000, 1100)) + source[1100:]
    yield Example("lib_smoke", "xdelta3/testing/lib_smoke.c#L19", source, target)


def size_bytes(n):
    # Every ExpectSize in the selected tests fits in one or two base-128 groups.
    if not 0 <= n < 16384:
        raise ValueError(n)
    return bytes([n]) if n < 128 else bytes([128 | (n >> 7), n & 127])


def html_cases(text):
    # Each branch of the HTML tests spells out a complete, successful delta.
    # Select the common header and the lines for that particular block size.
    for name, fixture, ranges in (
        ("html1-block-lt16", 1, [(785, 795), (796, 815)]),
        ("html1-block-16-56", 1, [(785, 795), (816, 831)]),
        ("html1-block-gt56", 1, [(785, 795), (832, 846)]),
        ("html1-target-matching", 1, [(849, 883)]),
        ("html1-literal", 1, [(886, 919)]),
        ("html2-block-le8", 2, [(978, 988), (989, 1002)]),
        ("html2-block-gt8", 2, [(978, 988), (1003, 1016)]),
    ):
        prefix = f"VCDiffHTML{fixture}Test::"
        source = string(text, prefix + "kDictionary") + b"\0"
        target_name = "kRedundantTarget" if len(ranges) == 1 else "kTarget"
        target = string(text, prefix + target_name)
        n = len(target)
        constants = {
            "VCD_SOURCE": 1, "sizeof(kDictionary)": len(source),
            "strlen(kTarget)": n, "strlen(kTarget) + 7": n + 7,
            "strlen(kRedundantTarget)": n, "strlen(kRedundantTarget) - 1": n - 1,
            "strlen(kRedundantTarget) + 0x0A": n + 10,
        }
        patch = bytearray()
        for start, end in ranges:
            for line in text.splitlines()[start - 1:end]:
                match = re.search(r"Expect(Byte|String|Size)\((.*?)\);", line)
                if not match:
                    continue
                kind, arg = match.groups()
                if kind == "String":
                    patch += target if arg == target_name else ast.literal_eval(arg).encode("ascii")
                else:
                    value = constants[arg] if arg in constants else ast.literal_eval(arg)
                    if isinstance(value, str):
                        value = ord(value)
                    patch += size_bytes(value) if kind == "Size" else bytes([value])
        yield Example(name, f"src/vcencoder_test.cc#L{ranges[-1][0]}", source, target, bytes(patch))


def google(folder):
    common, windows, enc, old, new = upstream(folder, GOOGLE, [
        "src/vcdecoder_test.cc", "src/vcdecoder4_test.cc", "src/vcencoder_test.cc",
        "testdata/configure.ac.v0.1", "testdata/configure.ac.v0.2",
    ])
    common, windows, enc = common.decode(), windows.decode(), enc.decode()
    source = string(common, "VCDiffDecoderTest::kDictionary")
    target = string(common, "VCDiffDecoderTest::kExpectedTarget")
    header = array(common, "VCDiffDecoderTest::kStandardFileHeader")
    constants = {"VCD_SOURCE": 1, "VCD_TARGET": 2, "static_cast<char>(kWindow2Size)": 61}
    for name, data in (("kDictionary", source), ("kExpectedTarget", target)):
        for part, value in zip(("First", "Second"), size_bytes(len(data))):
            constants[f"{part}ByteOfStringLength({name})"] = value
    standard = array(common, "VCDiffStandardDecoderTest::kWindowHeader", constants)
    standard += array(common, "VCDiffStandardDecoderTest::kWindowBody", constants)
    yield Example("standard", "src/vcdecoder1_test.cc#L33", source, target, header + standard)
    multi = array(windows, "VCDiffStandardWindowDecoderTest::kWindowBody", constants)
    yield Example("standard-windows", "src/vcdecoder4_test.cc#L249", source, target, header + multi)
    yield from html_cases(enc)

    # The simple encoder takes sizeof(dictionary), the decoder fixture uses strlen.
    target = string(enc, "VCDiffEncoderTest::kTarget")
    source = string(enc, "VCDiffEncoderTest::kDictionary") + b"\0"
    yield Example("null-dictionary", "src/vcencoder_test.cc#L219", b"", target)
    yield Example("simple", "src/vcencoder_test.cc#L238", source, target,
                  options=("--target_matches",))
    for number, line, options in ((23, 307, ("--buffersize=1",)), (29, 377, ()),
                                  (30, 393, ("--target_matches",))):
        yield Example(f"configure-{number}", f"src/vcdiff_test.sh#L{line}", old, new,
                      options=options)


def encode(commit, case, src):
    if commit == XD:
        cmd = [REF / "xdelta3", "-e", "-D", "-S", "none", "-A", "-n", "-c", "-s", src]
    else:
        cmd = [REF / "vcdiff", "encode", f"--dictionary={src}", *case.options]
    return subprocess.run(cmd, input=case.target, stdout=subprocess.PIPE, check=True,
                          timeout=5).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True, help="directory of pinned .tar.gz files")
    parser.add_argument("--output", type=Path, required=True, help="new directory for fixtures and results")
    args = parser.parse_args()
    os.environ.pop("XDELTA", None)
    args.output.mkdir(parents=True, exist_ok=False)
    failures = checks = cases = 0
    with (args.output / "status.csv").open("w", newline="") as log:
        rows = csv.writer(log)
        rows.writerow(["project", "example", "patch_origin", "source_bytes", "patch_bytes",
                       "target_bytes", "candidate", "exit", "status", "stderr", "source_url"])
        for commit, generate in ((XD, xdelta), (GOOGLE, google)):
            repo = PINS[commit][0]
            for case in generate(args.sources):
                folder = args.output / case.name
                folder.mkdir()
                src, delta = folder / "source", folder / "patch"
                src.write_bytes(case.source)
                (folder / "expected").write_bytes(case.target)
                patch = case.patch or encode(commit, case, src)
                if not patch.startswith(b"\xd6\xc3\xc4\0\0") or len(patch) == 5:
                    raise ValueError(f"{case.name}: expected a standard delta with windows")
                delta.write_bytes(patch)
                origin = "published" if case.patch else "pinned encoder"
                url = f"https://github.com/{repo}/blob/{commit}/{case.reference}"
                cases += 1
                for name in CANDIDATES:
                    out = folder / name
                    cmd = [ROOT / "build/verified" / name, src, delta, out]
                    result = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
                    (folder / f"{name}.stderr").write_bytes(result.stderr)
                    (folder / f"{name}.stdout").write_bytes(result.stdout)
                    ok = (result.returncode == 0 and not result.stdout and not result.stderr
                          and out.is_file() and out.read_bytes() == case.target)
                    failures += not ok
                    checks += 1
                    rows.writerow([repo, case.name, origin, len(case.source), len(patch),
                                   len(case.target), name, result.returncode, "pass" if ok else "fail",
                                   result.stderr.decode(errors="replace"), url])
                    if not ok:
                        print(f"Unexpected result for {case.name} on {name}. See {folder}")
    print(f"{cases} positive examples, {checks} decodes, {failures} failures.")
    if failures or cases != 19:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
