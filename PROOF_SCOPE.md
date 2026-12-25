# Proof Scope & Trust Assumptions (`PROOF_SCOPE.md`)

## Top-Level Theorem

For every `source: &[u8]`, `patch: &[u8]`, and caller-supplied `out: &mut [u8]` satisfying the documented resource bounds (`#![total]`):

1. **Termination & Panic Freedom:** `decode(source, patch, out)` always terminates and never panics.
2. **Memory Safety:** Never reads outside `source` or `patch`, and never reads/writes outside `out`.
3. **Soundness (Acceptance):** If `twin.decode source patch ≡ Ok expected` and `length expected ≤ length out`, then `decode` returns `Ok (length expected)` and `take (length expected) out_new ≡ expected`.
4. **Completeness (Rejection):** If `twin.decode source patch ≡ Err e`, then `decode` returns `Err e` (or `Err Error.OutputTooSmall` if `out` is too small when specified).
5. **Frame Property:** On success, bytes in `out` beyond `result` are unmodified (or strictly bounded within `[0, written)` as specified).

## Trusted Computing Base (Explicit & Honest)

Per Anthropic's `rattle/docs/THREAT_MODEL.md`:
- **Trusted:** Rattle surface-to-MIR frontend, Rust implementation of AnTT proof checker, x86-64/Linux operational model (`x86-model`), and stack/heap overflow bounds (Rattle models stack overflow as an abort; we keep call depth bounded and zero-heap in the core decoder).
- **Untrusted & Verified:** Every decoder crate (`integers`, `addresses`, `instructions`, `decoder`), including any `unsafe` slice/pointer indexing and inline AVX2/AVX-512 SIMD routines, verified down to emitted x86-64 Linux bytes.
- **Specification Validation (Closing the Spec Gap):** The `format/` reference spec (`twin`) is independently cross-checked via `oracle/run_diff.py` against `xdelta3`, `open-vcdiff`, and RFC 3284 test vectors, plus spec-mutation tests.
