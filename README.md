# rattle-vcdiff

Formally verified **RFC 3284 VCDIFF** binary patch decoder written in **Anthropic's Rattle** with **AnTT** machine-checked correctness proofs, benchmarked against `xdelta3` and Google's `open-vcdiff`.

> **Honest Proof Scope:** Machine-checked functional correctness under Rattle's documented MIR/x86-64/Linux model and threat model (`PROOF_SCOPE.md`). Rattle is an unmaintained research preview; this library is an engineering & formal-verification showcase, not an audited production dependency.

## Why VCDIFF in Rattle?

1. **Unclaimed in the Rattle ecosystem** (verified against GitHub and the 1,988-entry `madewithrattle.com` directory as of Dec 25, 2026).
2. **Real-world algorithmic depth in a bounded footprint:** variable-length base-128 integers, 4-mode address cache (`SELF`, `HERE`, `NEAR`, `SAME`), 256-entry default instruction table with paired ops, and **overlapping self-referential target `COPY`** (e.g., `ab` + copy 6 bytes from offset 0 → `abababab`).
3. **Real RFC 3284 specification disagreement:** `xdelta3` strictly forbids a single `COPY` spanning source → target, whereas Google's `open-vcdiff` permits it. We specify our strict RFC 3284 profile explicitly in `SPEC.md` and test against *both* references.
4. **Twin-spec + multi-variant optimization:** Follows Anthropic's `examples/zlib` design—one small, crystal-clear reference decoder (`format/`) mirrored into AnTT (`twin`), proved equivalent to both scalar and AVX2/AVX-512 optimized decoders (`decoder/`).

## Layout

```text
rattle-vcdiff/
├── MODULE.bazel / BUILD.bazel / .bazelrc / .bazelversion
├── AGENTS.md           # Agent rules & Rattle/AnTT workflow
├── PORTING.md          # Phase-by-phase implementation & proof contract
├── SPEC.md             # Documented RFC 3284 v0 profile & spec decisions
├── PROOF_SCOPE.md      # Exact top-level theorem & Rattle trust assumptions
├── UPSTREAM.lock       # Pinned Rattle commit, RFC 3284, xdelta3 & open-vcdiff refs
├── DECISIONS.md        # Architecture decision ledger
├── docs/pitfalls.md    # Recurring proof/spec mistakes and rules preventing them
├── format/             # Compact RFC 3284 reference decoder + AnTT twin spec
├── integers/           # Phase 1: bounded base-128 varint reader + proofs
├── addresses/          # Phase 5: SELF/HERE/NEAR/SAME address cache + proofs
├── instructions/       # Phase 3/4/6: ADD/RUN/COPY + 256-entry default code table
├── decoder/            # Phase 7/8: scalar + optimized (AVX2/AVX-512) decoders
├── cli/                # Standalone x86-64 Linux CLI binary
├── oracle/             # Independent Python + xdelta3/open-vcdiff differential oracle
├── corpus/             # RFC fixtures, boundary disagreements, regressions
├── benchmarks/         # Throughput & latency harnesses
└── scripts/            # Toolchain bootstrap helper
```

## Quick Start (x86-64 Linux with AVX2 — e.g. Omarchy / Geekom A8)

```bash
# 1. Run the independent RFC 3284 differential oracle self-test right now (no Rattle required yet)
python3 oracle/run_diff.py --selftest

# 2. Bootstrap pinned Rattle toolchain (requires rustup + x86_64-unknown-linux-musl + bazelisk)
./scripts/bootstrap-rattle.sh

# 3. Iterate fast with --unproved or function-prefix .dev targets, then run full verified build:
bazel build //integers:all //addresses:all //instructions:all //decoder:all
```
