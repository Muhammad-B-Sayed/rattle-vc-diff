#!/usr/bin/env python3
"""Translate the reviewed Linux 0.2 Rattle sources to native/src/core.rs."""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
from textwrap import indent

NATIVE = Path(__file__).resolve().parent
OUTPUT = NATIVE / "src/core.rs"
REVISION = "34904be03462301f294d5747765e8e737ec1b681"
SOURCE = None

# These edits depend on the exact syntax of each file. Review the translation
# before updating any digest. Normalize checkout line endings on Windows.
INPUTS = {
    "plan/src/lib.rt": "4f97c8e7fab5a3d34ee539f5ece18923e380f465264ae91b4dd7fc88376b7f17",
    "integers/src/lib.rt": "9da522a13d7a8c3c248fe5b27af56026b62d0ed15880ff1d04a9daab238c0c5f",
    "format/src/lib.rt": "cbf68857e71d571b1db68c6818b85f8153edf61313d1c9e7bdb5c7ab6f51ed03",
    "format/src/code.rt": "7ab95fcf8535279c0a415f6c90476f93ab245be31206e504934addd7016b0ddd",
    "format/src/reader.rt": "289c7643b35a8f589fd98763696d0fee295ed88325857ba3e65757035b539bee",
    "addresses/src/lib.rt": "3a1b04fd34bedb7be425014c759f5ead421cc525e23fa63dfa5b0121ffb0fc52",
    "instructions/src/lib.rt": "7184692c1f5910c31c4d8de4e563718232948c7b9374f7c77744ca1c51db71e0",
    "instructions/src/table.rt": "d1272884d67611e7c8d9b084e8163c51eb9b8ee7d46d45d7a5e1cd2fc382717e",
    "bulk/src/lib.rt": "6acb2015adc55a0f073b045aef3956a34e4ba8716cde2044ecd6f1820ec9f797",
    "wide/src/lib.rt": "5d8d434cb3a8df7e3b8f320997d19251d0b1839fbd6710326a7bc843631bff22",
    "checksum/src/lib.rt": "b189d481a8b72ee321bf7fe0afb5edc8b8064b2cf84bc71a0d6301a4ac880e84",
    "checksum/fast/src/lib.rt": "f84d7b5a8260ee4cd0cda72c924828c07206bdf42b69d82b3f168c2299759f06",
    "decoder/src/lib.rt": "0e33ffd970835b97826e4577f47a490fd8fc3b0c05965507b01e4a03799243a9",
}


def extract(path, start, stop=None):
    if SOURCE is None:
        try:
            text = subprocess.check_output(["git", "show", f"{REVISION}:{path}"],
                                           cwd=NATIVE, encoding="utf-8")
        except (OSError, subprocess.CalledProcessError):
            raise SystemExit(f"Supply --source-root pointing to Linux 0.2 sources at {REVISION}")
    else:
        text = (SOURCE / path).read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode()).hexdigest()
    if digest != INPUTS[path]:
        raise SystemExit(f"{path} changed (sha256 {digest}). Review native/generate.py before updating INPUTS.")
    left = text.index(start)
    right = text.index(stop, left) if stop else len(text)
    body = text[left:right].strip()
    body = re.sub(r"(?m)^    ghost (?:src|source): .*\n", "", body)
    # Contracts run from the signature to the unindented opening brace.
    body = re.sub(r"\n    (?:requires|ensures)\b.*?\n\{", " {", body, flags=re.S)
    body = re.sub(r"(?ms)^#\[test\]\n.*?^\}\n*", "", body)
    body = re.sub(r"(?m)^ghost .*\n+", "", body)
    return f"// {path}\n{body.rstrip()}"


def module(name, *parts):
    body = indent("\n\n".join(parts), "    ")
    return f"mod {name} {{\n{body}\n}}"


def planner():
    # Keep the Rattle window planner's checks and cache updates. Replace the
    # unbounded Vec of parts by a fallible visitor, one operation at a time.
    path = "plan/src/lib.rt"
    types = extract(path, "#[derive(Clone, Copy)]", "#[derive(Drop)]")
    push = extract(path, "fn push<'a>(", "fn execute<'a>(")
    push = push.replace("fn push<'a>(", "fn push<'a, E: From<DecodeError>>(")
    push = push.replace("parts: &mut Vec<Part<'a>>", "emit: &mut impl FnMut(Part<'a>) -> Result<(), E>")
    push = push.replace("Result<usize, DecodeError>", "Result<usize, E>")
    push, count = re.subn(r"parts\.push\((Part::.*)\);", r"emit(\1)?;", push)
    if count != 5:
        raise SystemExit("Review the planner's output operations")
    body = extract(path, "fn execute<'a>(", "fn window<'a>(")
    body = body.replace("fn execute<'a>(", "pub fn visit<'a, E: From<DecodeError>>(")
    body = body.replace("offset: usize, ", "")
    body = body.replace(") -> Result<Window<'a>, DecodeError>", "    mut emit: impl FnMut(Part<'a>) -> Result<(), E>,\n) -> Result<(), E>")
    start = body.index("        let mut parts = Vec::new();")
    end = body.index("    let mut cache", start)
    body = body[:start] + "        return emit(Part::Literal(data));\n    }\n" + body[end:]
    body = re.sub(r"    let mut parts = Vec::with_capacity.*\n", "", body)
    # The CLI obtains these lengths from checked u32 varints. Keep the same
    # arithmetic bounds even when a library caller invokes visit directly.
    body = body.replace("    if codes.len() > 1", """    if dictionary > u32::MAX as usize || size > u32::MAX as usize {
        return Err(DecodeError::IntegerOverflow);
    }
    if codes.len() > 1""")
    body = body.replace("&mut parts,", "&mut emit,")
    body = body.replace("Ok(Window { offset, length: dictionary, size, parts })", "Ok(())")
    code = re.sub(r"Err\((DecodeError::\w+)\)", r"Err(\1.into())", push + "\n\n" + body)
    if "parts." in code or "ghost" in code or code.count("{") != code.count("}"):
        raise SystemExit("Unexpected planner syntax")
    return module("plan", "use super::{addresses, byte, instructions, number, piece, Cache, DecodeError, Op};\n"
                  "use instructions::lookup;", types, code)


def checksums():
    # extract() strips the machine code with the contracts. Keep Rattle's
    # block32 fallback and batching, routing full vectors to Rust intrinsics.
    path = "checksum/fast/src/lib.rt"
    credit = extract(path, "// Copyright", "//! Adler")
    rows = extract(path, "const MODULUS", "/// What the first")
    fast = extract(path, "asm fn block32", "// Cross-check block")
    fast = fast.replace("asm fn block32", "fn block32")
    fast = fast.replace("if WIDTH == 32 { block32(bytes, count) } else { block(bytes, count) }",
                        "checksum::selected::<WIDTH>(&bytes[..count]).unwrap_or_else(|| block32(bytes, count))")
    fast = fast.replace("/// Uses VNNI on the AVX-512 build and AVX2 on the default build.",
                        "/// Prefer 64-byte vectors when VNNI is available.")
    fast = fast.replace("/// Use AVX2 even when the program also includes the VNNI kernel.",
                        "/// Use the 32-byte kernel even when VNNI is available.")
    return module("fast", "use super::super::checksum;", credit, rows, fast)


def generate():
    # The format crate also contains the vector-based interpreter. Only take
    # shared types and framing. The instruction lookup uses the packed table.
    framing = extract("format/src/lib.rt", "#[derive", "fn window(")
    framing = framing.replace("Clone, Copy", "Clone, Copy, Debug, PartialEq, Eq")
    framing = framing.replace("pub fn checksum_word", """///
/// # Panics
/// The caller must validate that the payload contains at least four bytes.
pub fn checksum_word""")
    op = extract("format/src/code.rt", "/// RUN", "/// Execute")
    integers = extract("integers/src/lib.rt", "#[derive")
    reader = extract("format/src/reader.rt", "pub fn byte")
    addresses = extract("addresses/src/lib.rt", "pub struct Cache")
    addresses = addresses.replace("    ghost within: { slot < 4 },\n", "")
    instructions = extract("instructions/src/lib.rt", "/// Consecutive")
    instructions = instructions.replace("core::slice::fill_bytes(dest, byte)", "dest.fill(byte)")
    instructions = instructions.replace("pub fn add(", "#[inline(always)]\npub fn add(")
    instructions = instructions.replace("dest.copy_from_slice(literal)", "crate::transfer::copy(dest, literal)")
    table = extract("instructions/src/table.rt", "static TABLE")
    wide = extract("wide/src/lib.rt", "/// Copy one")
    wide = wide.replace("pub asm fn", "#[inline(always)]\npub fn")
    bulk = extract("bulk/src/lib.rt", "/// The source")
    # Preserve the same call boundaries in the hot loop as the Rattle
    # optimizer. In particular, a constant WIDTH removes two unused branches.
    integers = integers.replace("pub fn decode_varint(", "#[inline(always)]\npub fn decode_varint(")
    reader = reader.replace("pub fn number(", "#[inline(always)]\npub fn number(")
    addresses = addresses.replace("pub fn read(", "#[inline(always)]\npub fn read(")
    bulk = bulk.replace("pub fn copy(", "#[inline(always)]\npub fn copy(")
    decoder = extract("decoder/src/lib.rt", "// A short literal", "#[test]")
    # Rust otherwise emits a call on every short literal or source copy.
    decoder = decoder.replace("#[inline]\npub fn put(", "#[inline(always)]\npub fn put(")
    # The default entry point keeps doubling for target copies. Its independent
    # checksum can use the same CPU-detected VNNI path as the 64-byte entry.
    # The explicit 32-byte entry remains available for direct AVX2 testing.
    decoder = decoder.replace("if WIDTH == 64 {", "if WIDTH != 32 {")
    decoder = decoder.replace("format::checksum_word", "checksum_word")
    decoder = decoder.replace(" The AVX-512 build selects the verified assembly routine.", "")
    reference = extract("checksum/src/lib.rt", "// Copyright", "#![targets") + "\n" + extract(
        "checksum/src/lib.rt", "/// RFC 1950")

    translated = module(
        "decoder",
        "use self::addresses::Cache;\nuse self::instructions::{add, lookup, run};\n"
        "pub use self::reader::{byte, number, piece};",
        framing,
        op,
        module("integers", integers),
        module("reader", "use super::{integers::{decode_varint, VarintError}, DecodeError};", reader),
        module("addresses", "use super::{reader, DecodeError};", addresses),
        module("instructions", "use super::{self as format, Op};", instructions, table),
        module("wide", wide),
        module("bulk", "use super::{self as format, instructions, wide};", bulk),
        checksums(),
        planner(),
        "pub use self::plan::{visit, Part};",
        decoder,
    )
    return """// Generated by python3 native/generate.py. Edit the generator to change this file.
// This Rust translation is outside the Rattle proofs.
#![deny(unsafe_code, unsafe_op_in_unsafe_fn)]

// Segment and section arithmetic can add several u32 lengths in usize.
#[cfg(not(target_pointer_width = "64"))]
compile_error!("The native decoder requires a 64-bit target");

mod checksum;
mod transfer;

pub use self::decoder::{
    byte, checksum_word, decode, decode_avx2, decode_avx512, delta, digest, header, number, piece,
    visit, DecodeError, Part,
};

/// Consume one window and return the cumulative number of bytes written.
pub fn window(
    source: &[u8],
    rest: &mut &[u8],
    out: &mut [u8],
    written: usize,
) -> Result<usize, DecodeError> {
    if written > out.len() {
        return Err(DecodeError::OutputTooSmall);
    }
    decoder::window::<0>(source, rest, out, written)
}

#[cfg(test)]
#[path = "core_tests.rs"]
mod tests;

#[cfg(test)]
#[rustfmt::skip]
""" + module("reference", reference) + """

// Keep the translated bodies in source form for comparison with Rattle.
#[allow(clippy::explicit_counter_loop, clippy::explicit_auto_deref, clippy::len_zero, clippy::too_many_arguments)]
#[rustfmt::skip]
""" + translated + "\n"


def main():
    global SOURCE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if core.rs is stale")
    parser.add_argument("--source-root", type=Path, help=f"Linux 0.2 source directory at {REVISION}")
    args = parser.parse_args()
    SOURCE = args.source_root
    expected = generate()
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != expected:
            raise SystemExit("native/src/core.rs is stale. Run python3 native/generate.py")
    else:
        OUTPUT.write_bytes(expected.encode())


if __name__ == "__main__":
    main()
