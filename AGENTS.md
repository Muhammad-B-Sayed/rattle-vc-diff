# AGENTS.md — rattle-vcdiff

Read `../REWRITE_PLAYBOOK.md`, `SPEC.md`, `PORTING.md`, `PROOF_SCOPE.md`, and `docs/pitfalls.md` before writing code or proofs.

Before writing any `.rt` or `.antt` file, read Anthropic's upstream skills in your local Rattle checkout (`$RATTLE_ROOT/skills/rattle/SKILL.md` and `$RATTLE_ROOT/skills/antt/SKILL.md`). Neither Rattle nor AnTT is Rust, Lean, or Agda.

## Hard Rules

1. **One theorem, multiple implementations:** All decoders (`scalar`, `avx2`, `avx512`) must prove equivalence to the exact same compact reference decoder in `format/` (`twin`), marked `#![total]` (terminates, never panics).
2. **Never weaken specs to make a proof pass:** Changes to `format/specs/` or `SPEC.md` require explicit maintainer review and must pass the independent `oracle/run_diff.py` suite (including `xdelta3` and `open-vcdiff` comparisons).
3. **Never touch protected verification files during implementation tasks:** Do not edit `UPSTREAM.lock`, `oracle/`, or `corpus/rfc3284/` when implementing a decoder crate.
4. **Keep crates small:** Standard Rattle builds reverify whole crates. Iterate using `.dev` targets with function-prefix selection or `--unproved`, then run full proved `bazel build` before completing a task.
5. **Spec-mutation sanity check:** Whenever a proof completes for a phase, verify that (a) mutating the implementation fails the proof build, and (b) mutating the spec fails `oracle/run_diff.py`.
6. **Stopping rule:** If 2 consecutive attempts fail the same proof obligation or oracle failure bucket, stop, minimize the counterexample, and diagnose the representation/invariant mismatch before continuing.
7. **Pitfalls ledger:** Record every subtle AnTT/Rattle/RFC pitfall in `docs/pitfalls.md` in the same commit that solves it.
