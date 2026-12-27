#!/usr/bin/env python3
"""Generate a disposable proof package. Build the printed target to check it.

    python3 scripts/check-format-spec.py --generate-only build/format_cases
    bazel build //build/format_cases:format_cases

For a mutation test, pass --spec PATH to check a copy of Window.antt in a
fresh package. Its imports still refer to the original format dependency.
"""

import argparse
import base64
from pathlib import Path
import shutil
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oracle.run_diff import BUNDLED, DEFAULT_CODE_TABLE, python_result, read_cases


BUILD = """load("@rattle//bazel:rules.bzl", "rattle_library")

rattle_library(
    name = "format_cases",
    deps = ["//format", "//checksum", "@rattle//library/std"],
)
"""

SOURCE = """#![targets("x86_64-linux")]
#![total]

pub fn identity(x: u8) -> u8
    ensures { result ≡ x }
{
    x
}
"""


def literal(data):
    return "[ " + ", ".join(map(str, data)) + " ]" if data else "[]"


def operation(item):
    op, size, mode = item
    if op == "COPY":
        return f"Op.Copy {size} {mode}"
    if op == "ADD":
        return f"Op.Add {size}"
    return {"RUN": "Op.Run", "NOOP": "Op.Nop"}[op]


def proofs(module):
    lines = [
        "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic",
        f"from {module} use decode, decode_bounded",
        "from Rattle.format.types use DecodeError as Error, code-Op as Op",
        "from Rattle.format.specs.Code use lookup",
        "from Rattle.checksum.specs use adler32",
        "from RattleGenerated.Prelude use Err, Ok, [], refl, ◌∷◌, ◌≡◌",
    ]
    cases = {}
    for case, source, patch in read_cases(BUNDLED, profile="v02"):
        name, expected = case["id"], case["expected"]
        actual = python_result(source, patch, profile="v02")
        if actual != expected:
            sys.exit(f"{name}: Python returned {actual}, fixture expects {expected}")
        if "ok" in expected:
            result = "Ok " + literal(base64.b64decode(expected["ok"], validate=True))
        else:
            result = "Err Error." + expected["err"]
        cases[name] = source, patch, result
        proof = f"fixture{len(cases)}"
        lines.extend([
            "", f"-- {name!r}",
            f"{proof} : decode {literal(source)} {literal(patch)} ≡ {result}",
            "unfolding native.List.replicate adler32",
            f"{proof} = refl",
        ])

    if len(cases) < 72:
        sys.exit(f"Expected at least 72 bundled cases, found {len(cases)}")

    def bounded(proof, name, capacity, error=None):
        source, patch, result = cases[name]
        if error:
            result = "Err Error." + error
        lines.extend([
            "", f"-- {name}",
            f"{proof} : decode_bounded {literal(source)} {literal(patch)} {capacity} ≡ {result}",
            "unfolding native.List.replicate adler32",
            f"{proof} = refl",
        ])

    bounded("exact_fit", "overlapping_copy", 8)
    bounded("short_buffer", "overlapping_copy", 7, "OutputTooSmall")
    # Corrupt the magic on the same eight-byte output so both errors apply.
    source, patch, _ = cases["overlapping_copy"]
    cases["bad_magic_short"] = source, b"\x00" + patch[1:], "Err Error.InvalidMagic"
    bounded("header_first", "bad_magic_short", 7)
    bounded("layout_first", "bad_partition", 0)
    bounded("short_before_instruction", "here_zero", 4, "OutputTooSmall")
    bounded("instruction_at_capacity", "here_zero", 5)
    # The first window produces eight bytes and the second adds five.
    bounded("both_fit", "prior_target", 13)
    bounded("second_short", "prior_target", 12, "OutputTooSmall")
    bounded("short_before_later_error", "prior_target_bounds", 7, "OutputTooSmall")
    if len(DEFAULT_CODE_TABLE) != 256:
        sys.exit("Expected 256 instruction codes")
    for code, (first, second) in enumerate(DEFAULT_CODE_TABLE):
        lines.extend([
            "", f"code{code} : lookup {code} ≡ ({operation(first)}, {operation(second)})",
            f"code{code} = refl",
        ])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--generate-only", type=Path, required=True, metavar="DIR",
                        help="empty package directory under build/")
    parser.add_argument("--spec", type=Path, help="substitute Window.antt for mutation testing")
    args = parser.parse_args()
    package = args.generate_only.resolve()
    if ROOT / "build" not in package.parents or (
        package.exists() and (not package.is_dir() or any(package.iterdir()))
    ):
        parser.error("choose a new or empty package directory under build/")
    checks = proofs("Rattle.format_cases.specs" if args.spec else "Rattle.format.specs.Window")
    (package / "src").mkdir(parents=True)
    (package / "proofs").mkdir()
    if args.spec:
        (package / "specs").mkdir()
        shutil.copyfile(args.spec, package / "specs/Lib.antt")
    (package / "src/lib.rt").write_text(SOURCE, encoding="utf-8")
    (package / "proofs/Lib.antt").write_text(checks, encoding="utf-8")
    (package / "BUILD.bazel").write_text(BUILD, encoding="utf-8")
    print(f"//{package.relative_to(ROOT)}:format_cases")


if __name__ == "__main__":
    main()
