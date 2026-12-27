#!/usr/bin/env python3
"""Check published VCDIFF vectors without building or running upstream code.

Native and derived cases are reported separately. --translate also uses the
pinned xdelta3 CLI. A supported case must match its known answer byte for byte.
"""
import argparse
from collections import Counter
import csv
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import VcdiffError, decode_vcdiff

MIB = 1 << 20
MAGIC = bytes.fromhex("d6c3c40000")

# name -> (URL, exact byte count, SHA-256). No moving branches or generated patches.
FILES = {
    "thinking.tgz": (
        "https://codeload.github.com/ThinkingJoules/vcdiff-utils/tar.gz/e4a4cf5f55f4c3c39920efc814219e6cb00c4b1d",
        41512, "3174906e6dc547117d189ab720417d11fec88686add675caa22a0c1126814714",
    ),
    "ably.tgz": (
        "https://codeload.github.com/ably/vcdiff-tests/tar.gz/b4f94c862a175268c7e7c5a848be462fd9f045e1",
        17659016, "18ec2a8cfc13d47b0ad462557ac3a439a5f56e979b883fb9f5bf42b4207227d8",
    ),
    "go2.tgz": (
        "https://codeload.github.com/PeronGH/godelta/tar.gz/2911ea673400749118c6051115fe4631dc38b35b",
        86116, "7c6b46c9f05d858392c5cf099a3e3dee3fcb33c0e4270181ada8179a1ade26a2",
    ),
    "rust.tgz": (
        "https://codeload.github.com/northaxosky/rust-crates/tar.gz/eda20a4bd8bf1fed6744d043006c99afbdcfe20a",
        448823, "f6dcb75d1ab0a67070ca68093315017b199add95f982b8da74ad9dd131ec8a5f",
    ),
    "speedy.tgz": (
        "https://codeload.github.com/Speedy37/vcdiff-rs/tar.gz/ef8a40fc318ba16491d0b4c95ff000e315642029",
        28466, "204de622243dad5ee353ba2748757beaf48953c540e14bd7ea678c2758ed776c",
    ),
    "haritos.tgz": (
        "https://codeload.github.com/haritos90/rom-patcher/tar.gz/525738c1411a7e82292cd739db945f55093c693a",
        146363, "63568d659fb42cb7f733173496decf8be14b68456cf9b65ac36df2cedd53d105",
    ),
    "js.tgz": (
        "https://codeload.github.com/ably-forks/vcdiff-decoder/tar.gz/50771aa5542732f24c154963e06b183b86fdf008",
        3139067, "ad81881fec70efc33ffe1ad6fcda9a7dd4482f485c02db51dbbaa30eba764774",
    ),
    "wms.tgz": (
        "https://codeload.github.com/wmsmacdonald/vcdiff-decoder/tar.gz/092589f238c9fcff1984e942b12a3c5874ad25cb",
        2919595, "132357512e8d2abfd401d84293a7a83d7fa82a753555429446aab433291815c5",
    ),
    "misc.tgz": (
        "https://codeload.github.com/ably-forks/MiscUtil.Compression.Vcdiff/tar.gz/ca80db5772fa97c7bf456cb362adb1c72a91c038",
        2775337, "f7698097db4eac9ddcd345c350baa600cc9e8098907fc9648750307e5bfd6cae",
    ),
    "net.tgz": (
        "https://codeload.github.com/SnowflakePowered/vcdiff/tar.gz/bb81fe49aade63008bbea1b98d6cbdf553e38ef9",
        2239409, "994d6bcddd15fcafdf0e9efef0620c9b13ff7c9ce32477fcf4c34c7ea1c67d52",
    ),
    "java.tgz": (
        "https://codeload.github.com/ehrmann/vcdiff-java/tar.gz/29041ee9dd6974aa72c46efddd31a1143a543495",
        154771, "4269ad4be8cc7029f7ae2e3cdd6cedbad72cb4349b580fdd0f580e80edc0eba9",
    ),
    "verver.tgz": (
        "https://codeload.github.com/maksverver/java-vcdiff/tar.gz/4a882312929ed67efe7f37c27661d8e7c7d590a5",
        1148560, "11c914b5f05d5474f2b22526652805324b3763ca0f802c6af0b1d365adcc9104",
    ),
    "xdelta-rs.tgz": (
        "https://static.crates.io/crates/xdelta-rs/xdelta-rs-0.1.0.crate",
        82026, "c1f2da36aa0973e9ad465f68f234ec6a851dc1cb64f659e3fbc30adcc4a7a8bd",
    ),
    "frit.json": (
        "https://raw.githubusercontent.com/Ferroin/frit/ecb7dd85902086292a7f08be99d81f71f15460a4/tests/core/file/patch/vcdiff_vectors.json",
        7987, "f1968b09e3295aa91e7653732c417f10063cdafd1fcd38002f3a75f5724dead4",
    ),
    "vcdiff_secondary_vectors.json": (
        "https://raw.githubusercontent.com/Ferroin/frit/ecb7dd85902086292a7f08be99d81f71f15460a4/tests/core/file/patch/vcdiff_secondary_vectors.json",
        213473, "6f6fd597481ce0b828f11ea2c7d210f7a13787aa641166e5519323ad782fd262",
    ),
    "igir.ts": (
        "https://raw.githubusercontent.com/emmercm/igir/8af72a9796fcf3a48a276ec5f636aa76b0791fe7/test/models/patches/vcdiffPatch.test.ts",
        11172, "822ee25c718bc04c97221a596329a75eaff29d8a4a3268c3bf9f33d4fe03051c",
    ),
}


def fetch(cache, offline):
    cache.mkdir(parents=True, exist_ok=True)
    for name, (url, size, digest) in FILES.items():
        path = cache / name
        if not path.exists():
            if offline:
                raise FileNotFoundError(f"missing cached fixture {path}")
            with tempfile.TemporaryDirectory(dir=cache) as d:
                tmp = Path(d) / name
                with urllib.request.urlopen(url, timeout=40) as src, tmp.open("wb") as dst:
                    remaining = size
                    while remaining:
                        chunk = src.read(min(remaining, MIB))
                        if not chunk:
                            raise ValueError(f"short download: {url}")
                        dst.write(chunk)
                        remaining -= len(chunk)
                    if src.read(1):
                        raise ValueError(f"oversize download: {url}")
                verify(tmp, size, digest)
                tmp.replace(path)
        else:
            verify(path, size, digest)


def verify(path, size, digest):
    with path.open("rb") as f:
        if path.stat().st_size != size or hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError(f"unexpected fixture content: {path}")


def archive(cache, name, prefix=""):
    # Read regular members as data only. No extraction to disk or upstream imports.
    data = {}
    with tarfile.open(cache / (name + ".tgz"), "r|gz") as tar:
        for entry in tar:
            path = entry.name.partition("/")[2]
            if entry.isfile() and path.startswith(prefix):
                data[path[len(prefix):]] = tar.extractfile(entry).read()
    return data


@dataclass(frozen=True)
class Case:
    suite: str
    name: str
    source: bytes
    patch: bytes
    target: bytes | None   # None = upstream expects rejection


def igir(cache):
    # Read only fixed hex strings. The four expressions below are literal
    # answers from the pinned TypeScript test, never evaluated as code.
    source = bytes(range(16))
    constants = {
        "SWAP": source[8:] + source[:8],
        "`00010203${'aa'.repeat(12)}`": source[:4] + b"\xaa" * 12,
        "'abcd'.repeat(8)": b"\xab\xcd" * 8,
        "'aa'.repeat(140_000)": b"\xaa" * 140000,
        "`${INPUT16}aabbccdd`": source + bytes.fromhex("aabbccdd"),
    }
    _, valid, invalid = (cache / "igir.ts").read_text().split("test.each([\n")
    pattern = r"\[\s*'([^']+)',\s*'([0-9a-f]+)',\s*([^,\n]+)"
    for block, count, positive in [(valid, 22, True), (invalid, 31, False)]:
        rows = re.findall(pattern, block.split("])('should")[0])
        if len(rows) != count:
            raise ValueError("unexpected igir test layout")
        for name, patch, expr in rows:
            target = None
            if positive:
                expr = expr.rstrip("]")
                target = constants[expr] if expr in constants else bytes.fromhex(expr.strip("'"))
            yield Case("igir-ts", name, source, bytes.fromhex(patch), target)


def frit(cache):
    # Upstream test_vcdiff.py and its two published JSON vector files.
    source = bytes(range(32)) * 10
    mixed = b"".join(bytes([i % 251]) * 37 + b"abcdefghijklmnopqrstuvwxyz0123456789" for i in range(500))
    for i, lines in enumerate(json.loads((cache / "frit.json").read_text())):
        yield Case("frit-python", f"xdelta3-{i}", source, bytes.fromhex("".join(lines)), mixed)
    targets = {
        "mixed": mixed,
        "alphabet": bytes(range(256)) + bytes(x % 16 if x % 3 else x for x in hashlib.shake_256(b"alphabet").digest(20000)),
        "groups": b"".join(bytes(x % 16 + 16 * (i % 16) for x in hashlib.shake_256(bytes([i])).digest(1024)) for i in range(64)),
    }
    for i, v in enumerate(json.loads((cache / "vcdiff_secondary_vectors.json").read_text())["vectors"]):
        yield Case("frit-python", f"{i}-{v['codec']}-{v['recipe']}", source,
                   bytes.fromhex("".join(v["patch"])), targets[v["recipe"]])


def go_random(seed):
    """Go math/rand/v2 PCG and IntN for godelta's deterministic fixture inputs."""
    mask = (1 << 64) - 1
    state = (seed << 64) | ((seed * 0x9E3779B97F4A7C15 + 1) & mask)
    mul = (2549297995355413924 << 64) + 4865540595714422341
    inc = (6364136223846793005 << 64) + 1442695040888963407

    def draw(n=None):
        nonlocal state
        while True:
            state = (state * mul + inc) % (1 << 128)
            hi = state >> 64
            hi = ((hi ^ (hi >> 32)) * 0xDA942042E4DD58B5) & mask
            x = ((hi ^ (hi >> 48)) * (state | 1)) & mask
            if n is None:
                return x
            if n & (n - 1) == 0:
                return x & (n - 1)
            if (x * n & mask) >= (1 << 64) % n:
                return (x * n) >> 64
    return draw


def go_data(seed, n):
    # PeronGH/godelta util_test.go specifies the dictionary, not a patch encoder.
    rand = go_random(seed)
    words = b"alpha bravo charlie delta echo window source target copy add run".split()
    words += [b"\n", b"\t", b"0000", b"ffff"]
    data = bytearray()
    while len(data) < n:
        op = rand(10)
        if op == 0:
            data.extend(rand() >> 32 & 255 for _ in range(rand(32)))
        elif op == 1:
            word = words[rand(len(words))]
            data += word[:1 + rand(len(word))] * (20 + rand(400))
        elif op == 2:
            if len(data) > 16:
                start = rand(len(data) - 8)
                data += data[start:start + 8 + rand(200)]
        else:
            data += words[rand(len(words))] + b" "
    return bytes(data[:n])


def go_pair(n):
    source = go_data(n, n)
    rand = go_random(n + 1)
    target = bytearray()
    pos = 0
    while pos < n:
        chunk = bytearray(source[pos:pos + 1 + rand(8000)])
        for _ in range(rand(4)):
            chunk[rand(len(chunk))] ^= 1 + rand(255)
        target += chunk
        pos += len(chunk)
        op = rand(5)
        if op in (0, 3):
            target += go_data(rand(), rand(6000))
        elif op == 1:
            pos += rand(2000)
        elif op == 2:
            start = rand(n)
            target += source[start:start + rand(5000)]
    return source, bytes(target) + source[-777:]


def haritos_pairs():
    # Source and answer recipes in tests/common/mod.rs. Every patch is prebuilt.
    def random(seed):
        while True:
            seed ^= seed << 13 & 0xffffffff
            seed ^= seed >> 17
            seed ^= seed << 5 & 0xffffffff
            yield seed

    def prose(seed, size):
        words = b"alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november oscar papa".split()
        rng = random(seed)
        text = bytearray()
        while len(text) < size:
            text += words[next(rng) % 16] + (b" " if next(rng) % 7 else b"\n")
        return bytes(text[:size])

    def noise(seed, size):
        rng = random(seed)
        return bytes(next(rng) & 255 for _ in range(size))

    def overwrite(target, seed, count, extra):
        rng = random(seed)
        pos = 0
        for _ in range(count):
            start, span = next(rng) % (len(target) - 12), 1 + next(rng) % 12
            target[start:start + span] = extra[pos:pos + span]
            pos += span

    source = prose(1, 24000)
    target = bytearray(source)
    overwrite(target, 2, 40, prose(3, 480))
    for stem in ("plain", "names", "digests-alone", "default", "lzma-unchecked"):
        yield stem, source, bytes(target) + prose(4, 3000)
    yield "lzma-identical", source, source
    source = prose(5, 100000)
    target = bytearray(source)
    overwrite(target, 6, 250, prose(7, 3000))
    for stem in ("lzma-windows", "djw"):
        yield stem, source, bytes(target) + prose(8, 12000)
    source = prose(9, 110000)
    target = bytearray(source)
    for i, (count, generator) in enumerate([(60, prose), (30, noise), (60, prose), (40, prose)]):
        region = memoryview(target)[32768*i:32768*i + 16384]
        overwrite(region, 10 + 2*i, count, generator(11 + 2*i, 12 * count))
    yield "lzma-sparse", source, bytes(target)
    source = prose(18, 2000)
    yield "lzma-growth", source, source + prose(19, 48000)
    blocks = [noise(20, 4000), noise(21, 4000)]
    target = bytearray().join(blocks[i % 61 == 0] for i in range(550))
    overwrite(target, 23, 40, noise(24, 480))
    yield "lzma-repeats", b"", bytes(target)
    rng = random(22)
    skew = bytearray()
    for i in range(56000):
        x = next(rng)
        skew.append(97 + (i // 400 % 8) * 4 + min(x & 3, (x >> 2) & 3))
    for stem in ("djw-groups", "djw-windows"):
        yield stem, b"", bytes(skew)
    yield "digest-target", b"", prose(25, 3000)


def plain(text):
    if "\\" in text or not text.isascii():
        raise ValueError("expected a plain ASCII literal in the pinned Rust tests")
    return text.encode("ascii")


def rust_literals(cache):
    # Extract complete literal byte arrays only. Ignore tests that invoke builders.
    code = archive(cache, "rust", "crates/vcdiff/tests/")["decode.rs"].decode()
    count = 0
    for name, body in re.findall(r"^fn (\w+)\(\) \{(.*?)^\}", code, re.M | re.S):
        literal = re.search(r"let delta = \[(.*?)\];", body, re.S)
        if not literal:
            continue
        source = plain(re.search(r'decode\(b"([^"]*)", &delta\)', body).group(1))
        answer = re.search(r'\.unwrap\(\), b"([^"]*)"', body)
        clean = re.sub(r"//[^\n]*", "", literal.group(1))
        patch = bytes(int(value, 0) for value in clean.split(",") if value.strip())
        yield Case("north-rust", name, source, patch, plain(answer[1]) if answer else None)
        count += 1
    if count != 16:
        raise ValueError("unexpected North Rust test layout")

    code = archive(cache, "thinking", "vcdiff-decoder/src/")["lib.rs"].decode()
    code = re.sub(r"//[^\n]*", "", code)
    tests = re.findall(r'fn (test_\w+)\(\)\s*\{\s*let mut src = Cursor::new\("([^"]+)"[^;]+;'
                       r'\s*let patch = vec!\[(.*?)\];.*?assert_eq!\((?:sink|str), "([^"]+)"', code, re.S)
    if len(tests) != 4:
        raise ValueError("unexpected vcdiff-utils test layout")
    for name, source, literal, target in tests:
        patch = bytes(int(value) for value in literal.split(",") if value.strip())
        yield Case("vcdiff-utils", name, plain(source), patch, plain(target))


def fixtures(cache):
    ably = archive(cache, "ably")
    for path in sorted(ably):
        if path.endswith("/delta.vcdiff"):
            parent = path.removesuffix("delta.vcdiff")
            target = None if path.startswith("targeted-negative/") else ably[parent + "target"]
            yield Case("ably", parent.rstrip("/"), ably[parent + "source"], ably[path], target)
    del ably
    yield from rust_literals(cache)
    yield from igir(cache)
    yield from frit(cache)

    for name, suite, prefix in [
        ("js", "ably-js", "test/fixtures/xdelta/"),
        ("wms", "wms-js", "test/fixtures/xdelta/"),
        ("misc", "misc-net", "DeltaCodec.Test/TestData/xdelta/"),
        ("verver", "verver-java", "src/test/resources/"),
    ]:
        data = archive(cache, name, prefix)
        for path in sorted(data):
            if path.endswith("delta"):
                base = path.removesuffix("delta")
                yield Case(suite, path, data[base + "dictionary"], data[path], data[base + "target"])

    java = archive(cache, "java", "cli/src/test/resources/com/davidehrmann/vcdiff/")
    for name in sorted(java):
        if ".vcdiff" in name:
            target = None if name.startswith("allocates_") else java["configure.ac.v0.2"]
            yield Case("ehrmann-java", name, java["configure.ac.v0.1"], java[name], target)

    net = archive(cache, "net", "src/VCDiff.Tests/patches/")
    for name in sorted(net):
        if name.endswith((".xdelta", ".openvcdiff")):
            source, target = "a.test", "b.test"
            if name.startswith("win_indicator_zero"):
                source, target = "empty.test", "win_indicator_zero.test"
            if name.startswith("external-"):
                source += {"bzip2": ".bz2", "compress": ".Z", "gzip": ".gz", "xz": ".xz"}[name[9:-7]]
            yield Case("snowflake-net", name, net[source], net[name], net[target])
    del net

    for name, suite, prefix in [
        ("rust", "north-rust", "crates/vcdiff/tests/fixtures/xdelta/"),
        ("xdelta-rs", "xdelta-rs", "tests/data/"),
    ]:
        data = archive(cache, name, prefix)
        for path in sorted(data):
            if path.endswith((".vcdiff", ".xdelta")):
                # The xdelta-rs DJW test is a refusal, unrelated to target.bin.
                expected = None if path == "djw.xdelta" else data["target.bin"]
                yield Case(suite, path, data["source.bin"], data[path], expected)
    data = archive(cache, "speedy", "tst/text-1/")
    yield Case("speedy-rust", "l.patch", data["src.txt"], data["l.patch"], data["target.txt"])
    data = archive(cache, "haritos", "tests/xdelta/")
    for stem, source, target in haritos_pairs():
        path = stem + ".xdelta"
        yield Case("haritos-rust", path, source, data[path], target)

    data = archive(cache, "go2", "testdata/")
    for n, names in [(100000, ["djw"]), (200000, ["none-multi", "nochecksum", "lzma-nosource"]),
                     (300000, ["lzma-single", "lzma-level1"]), (400000, ["lzma-multi"])]:
        source, target = go_pair(n)
        for name in names:
            path = name + ".vcdiff"
            yield Case("godelta", path, b"" if name == "lzma-nosource" else source, data[path], target)


def uint(buf, pos):
    value = 0
    while True:
        b = buf[pos]
        value = value * 128 + (b & 127)
        pos += 1
        if b < 128:
            return value, pos


def encoded(n):
    result = bytearray([n & 127])
    while n >= 128:
        n >>= 7
        result.append(128 | (n & 127))
    return result[::-1]


def projected(case):
    """Strip only xdelta application headers and verified four-byte Adler checks.

    Keep the data, instruction and address sections intact. No secondary
    compression, custom tables, version S or invalid input transformations.
    """
    p = case.patch
    target = case.target
    if target is None or p[:4] != MAGIC[:4] or p[4] not in (0, 4):
        return None
    pos = 5
    if p[4] == 4:
        count, pos = uint(p, pos)
        pos += count
    result = bytearray(MAGIC)
    written = 0
    while pos < len(p):
        flags = p[pos]
        if flags & ~7:
            raise ValueError(f"unexpected window flags in {case.name}")
        result.append(flags & ~4)
        pos += 1
        start = pos
        if flags & 3:
            _, pos = uint(p, pos)
            _, pos = uint(p, pos)
        result += p[start:pos]
        length, pos = uint(p, pos)
        end = pos + length
        size, cursor = uint(p, pos)
        if end > len(p) or cursor >= end or p[cursor] != 0:
            raise ValueError(f"unexpected window layout: {case.name}")
        cursor += 1
        total = 0
        for _ in range(3):
            section, cursor = uint(p, cursor)
            total += section
        check_size = 4 if flags & 4 else 0
        if cursor + check_size + total != end:
            raise ValueError(f"section lengths disagree: {case.name}")
        if check_size:
            checksum = int.from_bytes(p[cursor:cursor+4], "big")
            if checksum != zlib.adler32(target[written:written+size]):
                raise ValueError(f"target checksum disagrees: {case.suite}/{case.name}")
        result += encoded(length - check_size)
        result += p[pos:cursor]
        result += p[cursor+check_size:end]
        written += size
        pos = end
    if written != len(target):
        raise ValueError(f"target length disagrees: {case.name}")
    return bytes(result) if result != p else None


def translate(cache, case):
    """Convert the remaining supported xdelta streams, or encode a fresh pair.

    Only for pinned known answers. Never retry a failed conversion as a new
    encoding. That would silently hide problems in either decoder.
    """
    p = case.patch
    # Version S, custom tables and FGK have no recode path in the pinned CLI.
    fresh = p[3] != 0 or p[4] & 2 or (p[4] & 1 and p[5] == 16)
    if case.suite == "snowflake-net" and case.name.startswith("external-"):
        # These patches address the original bytes inside compressed files.
        data = archive(cache, "net", "src/VCDiff.Tests/patches/")
        case = replace(case, source=data["a.test"])
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        src, inp, out = [Path(tmp) / name for name in ("source", "input", "output")]
        opts = ["-D", "-R", "-S", "none", "-A", "-n"]
        if fresh:
            src.write_bytes(case.source)
            inp.write_bytes(case.target)
            cmd = ["-e", *opts, "-s", src, inp, out]
        else:
            inp.write_bytes(p)
            cmd = ["recode", *opts, inp, out]
        subprocess.run([ROOT / "build/references/xdelta3", *cmd], check=True,
                       stdin=subprocess.DEVNULL, timeout=15)
        converted = replace(case, patch=out.read_bytes())
        if expectation(converted) != "decode":
            raise ValueError(f"non-standard converted patch: {case.name}")
        return ("reencoded" if fresh else "recoded"), converted


def sha(data):
    return hashlib.sha256(data).hexdigest()


# Three positive assertions in vcdiff-utils conflict with RFC 3284. Preserve the
# upstream answers in the CSV and explicitly check these project rejections.
# Opcode 183 adds three bytes, but only two data bytes remain. In the other
# cases COPY would produce 6 + 3 > 8 and 7 + 12 > 14 bytes respectively.
CONFLICTS = {
    ("vcdiff-utils", "test_src_apply"): "Truncated",
    ("vcdiff-utils", "test_kitchen_sink"): "SizeMismatch",
    ("vcdiff-utils", "test_kitchen_sink2"): "SizeMismatch",
}


def expectation(case):
    if (case.suite, case.name) in CONFLICTS:
        return CONFLICTS[case.suite, case.name]
    # All extension-bearing negatives in this inventory declare them up front.
    p = case.patch
    if len(p) >= 5 and p[:3] == MAGIC[:3]:
        if p[3]:
            return "UnsupportedVersion"
        if p[4] or (len(p) > 5 and p[5] & 4):
            return "UnsupportedFeature"
        if case.target is not None:
            pos = 5
            while pos < len(p):
                flag = p[pos]
                if flag & 4:
                    return "UnsupportedFeature"
                pos += 1
                if flag & 3:
                    _, pos = uint(p, pos)
                    _, pos = uint(p, pos)
                length, pos = uint(p, pos)
                pos += length
    return "reject" if case.target is None else "decode"


ERRORS = {"InvalidMagic", "UnsupportedVersion", "UnsupportedFeature", "Truncated",
          "TruncatedVarint", "IntegerOverflow", "InvalidWindowBounds", "InvalidAddress",
          "CrossSegmentCopy", "OutputTooSmall", "SizeMismatch", "ChecksumMismatch"}


def check(candidate, work, case, patch, expected):
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        src, delta, out = (Path(tmp) / n for n in ("source", "delta", "output"))
        src.write_bytes(case.source)
        delta.write_bytes(patch)
        sentinel = b"previous output"
        if expected != "decode":
            out.write_bytes(sentinel)
        try:
            run = subprocess.run([candidate, src, delta, out], capture_output=True,
                                 stdin=subprocess.DEVNULL, timeout=10)
        except subprocess.TimeoutExpired:
            return "timeout", "", "", "", False
        error = run.stderr.decode(errors="replace").strip()
        diagnostic = error.removeprefix("ERR:")
        result = "decode" if run.returncode == 0 else diagnostic or f"exit {run.returncode}"
        length = out.stat().st_size if out.is_file() else None
        digest = ""
        if expected == "decode":
            ok = run.returncode == 0 and not run.stderr and length == len(case.target)
            if ok:
                actual = out.read_bytes()
                digest = sha(actual)
                ok = actual == case.target
        else:
            ok = (run.returncode == 1 and out.is_file() and out.read_bytes() == sentinel
                  and error == "ERR:" + diagnostic
                  and diagnostic in ERRORS and (expected == "reject" or diagnostic == expected))
            length = ""
        return result, run.returncode, length, digest, ok and not run.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, default=ROOT / "build/verified/scalar")
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()) / "rattle-public-patches")
    parser.add_argument("--csv", type=Path, help="default: CACHE/CANDIDATE.csv")
    parser.add_argument("--offline", action="store_true", help="require a populated cache")
    parser.add_argument("--profile", choices=("v01", "v02"), default="v01")
    parser.add_argument("--project", action="store_true", help="also check separately labelled v0 projections")
    parser.add_argument("--translate", action="store_true",
                        help="include projections, xdelta3 recodes and fresh standard encodings")
    args = parser.parse_args()
    os.environ.pop("XDELTA", None)
    candidate = args.candidate.resolve(strict=True)
    binary = sha(candidate.read_bytes())
    cache = args.cache.resolve()
    fetch(cache, args.offline)
    report = args.csv or cache / (candidate.name + ".csv")
    report.parent.mkdir(parents=True, exist_ok=True)
    totals = Counter()
    seen = {}
    failures = 0
    conflicts = 0
    with report.open("w", newline="", encoding="utf-8") as f:
        rows = csv.writer(f, lineterminator="\n")
        rows.writerow(["candidate", "suite", "fixture", "form", "expected", "observed",
                       "exit", "pass", "upstream_conflict", "duplicate_of", "source_bytes", "patch_bytes",
                       "target_bytes", "output_bytes", "source_sha256", "patch_sha256",
                       "target_sha256", "output_sha256", "candidate_sha256"])
        for c in fixtures(cache):
            conflict = (c.suite, c.name) in CONFLICTS
            conflicts += int(conflict)
            target = sha(c.target) if c.target is not None else ""
            original = expectation(c)
            wanted = original
            # Keep all v01 projections for an identical comparison, even
            # when the v02 program accepts the original patch directly.
            if args.profile == "v02" and original == "UnsupportedFeature" and c.patch[4] in (0, 4):
                if c.target is not None:
                    if projected(c) is not None:
                        wanted = "decode"
                else:
                    try:
                        decode_vcdiff(c.source, c.patch, profile="v02")
                    except VcdiffError as error:
                        wanted = error.code
                    else:
                        raise ValueError(f"unexpected positive without a known target: {c.name}")
            variants = [("native", c)]
            if ((args.project or args.translate) and c.target is not None
                    and original in ("UnsupportedFeature", "UnsupportedVersion")):
                plain = projected(c)
                if plain is not None:
                    variants.append(("projected", replace(c, patch=plain)))
                elif args.translate:
                    variants.append(translate(cache, c))
            for form, case in variants:
                expected = wanted if form == "native" else "decode"
                source = sha(case.source)
                patch = case.patch
                key = (source, sha(patch), target)
                previous = seen.get(key, "")
                seen.setdefault(key, f"{c.suite}/{c.name}/{form}")
                got, code, size, digest, ok = check(candidate, cache, case, patch, expected)
                rows.writerow([candidate.name, c.suite, c.name, form, expected, got, code, int(ok),
                               int(conflict), previous, len(case.source),
                               len(patch), len(c.target) if target else "",
                               size, source, key[1], target, digest, binary])
                totals[form, expected] += 1
                if not ok:
                    failures += 1
                    print(f"FAIL {c.suite}/{c.name} {form}: wanted {expected}, got {got} (exit {code})", flush=True)
    for (form, expected), count in totals.items():
        print(candidate.name, form, expected, count)
    counts = Counter()
    for (form, _), count in totals.items():
        counts[form] += count
    inventory = Counter(native=239)
    if args.project or args.translate:
        inventory.update(projected=68)
    if args.translate:
        inventory.update(recoded=37, reencoded=17)
    if conflicts != len(CONFLICTS) or counts != inventory:
        raise ValueError("fixture inventory changed")
    if sha(candidate.read_bytes()) != binary:
        raise RuntimeError("candidate changed during this run")
    print(f"{conflicts} documented upstream conflicts checked separately")
    print(f"{len(seen)} unique input/answer combinations, {failures} failures. {report}")
    return int(failures != 0)


if __name__ == "__main__":
    raise SystemExit(main())
