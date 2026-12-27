#!/usr/bin/env python3
"""Translate the reviewed scalar Rattle sources to native/src/core.rs."""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
from textwrap import indent

NATIVE = Path(__file__).resolve().parent
OUTPUT = NATIVE / "src/core.rs"
# The preview is a separate v0.1 program. Its input never follows the Linux
# development branch. Keep checking each file digest even in a Git checkout.
PREVIEW = "0c75a6db4c6aa2d1ab524f2e6f72b2de4e7877fc"
SOURCE = None

# These edits depend on the exact syntax of each file. Review the translation
# before updating any digest. Normalize checkout line endings on Windows.
INPUTS = {
    "plan/src/lib.rt": "afc50929b242dd575b95fdca78e97b4aa0d1df95015eea9cf3f2a03b72d3acad",
    "integers/src/lib.rt": "9da522a13d7a8c3c248fe5b27af56026b62d0ed15880ff1d04a9daab238c0c5f",
    "format/src/lib.rt": "af4f23d55fdba69ae7427304cf129da393cf75e641095e862d00acb019b4723f",
    "format/src/code.rt": "7ab95fcf8535279c0a415f6c90476f93ab245be31206e504934addd7016b0ddd",
    "format/src/reader.rt": "289c7643b35a8f589fd98763696d0fee295ed88325857ba3e65757035b539bee",
    "addresses/src/lib.rt": "3a1b04fd34bedb7be425014c759f5ead421cc525e23fa63dfa5b0121ffb0fc52",
    "instructions/src/lib.rt": "7184692c1f5910c31c4d8de4e563718232948c7b9374f7c77744ca1c51db71e0",
    "instructions/src/table.rt": "d1272884d67611e7c8d9b084e8163c51eb9b8ee7d46d45d7a5e1cd2fc382717e",
    "bulk/src/lib.rt": "6acb2015adc55a0f073b045aef3956a34e4ba8716cde2044ecd6f1820ec9f797",
    "decoder/src/lib.rt": "20e3c87bedf903c396f973091176d359dc91dd50f5e8d771c84afb7c86c89736",
}


def extract(path, start, stop=None):
    if SOURCE is None:
        try:
            text = subprocess.check_output(["git", "show", f"{PREVIEW}:{path}"],
                                           cwd=NATIVE, encoding="utf-8")
        except (OSError, subprocess.CalledProcessError):
            raise SystemExit("Supply --source-root pointing to v0.1.0-preview.3 sources")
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


def generate():
    # The format crate also contains the vector-based interpreter. Only take
    # shared types and framing. The instruction lookup uses the packed table.
    framing = extract("format/src/lib.rt", "#[derive", "fn window(")
    framing = framing.replace("Clone, Copy", "Clone, Copy, Debug, PartialEq, Eq")
    op = extract("format/src/code.rt", "/// RUN", "/// Execute")
    integers = extract("integers/src/lib.rt", "#[derive")
    reader = extract("format/src/reader.rt", "pub fn byte")
    addresses = extract("addresses/src/lib.rt", "pub struct Cache")
    addresses = addresses.replace("    ghost within: { slot < 4 },\n", "")
    instructions = extract("instructions/src/lib.rt", "/// Consecutive")
    instructions = instructions.replace("core::slice::fill_bytes(dest, byte)", "dest.fill(byte)")
    table = extract("instructions/src/table.rt", "static TABLE")
    bulk = extract("bulk/src/lib.rt", "/// The source")
    bulk = bulk.replace("""    if size == 64 {
        wide::copy64(to, from);
    } else if size == 32 {
        wide::copy32(to, from);
    } else {
        to.copy_from_slice(from);
    }""", "    to.copy_from_slice(from);")
    decoder = extract("decoder/src/lib.rt", "// One operation", "/// Expand target")

    scalar = module(
        "scalar",
        "use self::addresses::Cache;\nuse self::instructions::{add, lookup, run};\n"
        "pub use self::reader::{byte, number, piece};",
        framing,
        op,
        module("integers", integers),
        module("reader", "use super::{integers::{decode_varint, VarintError}, DecodeError};", reader),
        module("addresses", "use super::{reader, DecodeError};", addresses),
        module("instructions", "use super::{self as format, Op};", instructions, table),
        module("bulk", "use super::{self as format, instructions};", bulk),
        planner(),
        "pub use self::plan::{visit, Part};",
        decoder,
    )
    return """// Generated by python3 native/generate.py. Edit the generator to change this file.
// This Rust translation is outside the Rattle proofs.
#![forbid(unsafe_code)]

// Segment and section arithmetic can add several u32 lengths in usize.
#[cfg(not(target_pointer_width = "64"))]
compile_error!("The native decoder requires a 64-bit target");

pub use self::scalar::{byte, decode, header, number, piece, visit, DecodeError, Part};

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
    scalar::window::<0>(source, rest, out, written)
}

/// Decode a length-delimited delta body using the selected dictionary.
pub fn delta(dictionary: &[u8], body: &[u8], tail: &mut [u8]) -> Result<usize, DecodeError> {
    scalar::delta::<0>(dictionary, body, tail)
}

#[cfg(test)]
#[path = "core_tests.rs"]
mod tests;

// Keep the translated bodies in source form for comparison with Rattle.
#[allow(clippy::explicit_counter_loop, clippy::explicit_auto_deref, clippy::len_zero, clippy::too_many_arguments)]
#[rustfmt::skip]
""" + scalar + "\n"


def main():
    global SOURCE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if core.rs is stale")
    parser.add_argument("--source-root", type=Path, help="v0.1.0-preview.3 source directory for an archive or shallow clone")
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
