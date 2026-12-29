# Build and test Rattle VCDIFF

These instructions build the Linux executables and check the Rattle proofs. Run the commands from the repository root. Use the Rattle checkout and Bazel version in [UPSTREAM.lock](../UPSTREAM.lock). The workspace expects `../_toolchains/rattle/rattle/build/rattle`. On a fresh machine, [the bootstrap script](../scripts/bootstrap-rattle.sh) builds the pinned compiler. Run it separately when the machine has several hours and enough free memory.

```bash
bazel build --jobs=2 //cli:rattle_vcdiff //cli:rattle_vcdiff_avx2
bazel-bin/cli/rattle_vcdiff original.bin update.vcdiff result.bin
bazel-bin/cli/rattle_vcdiff_avx2 original.bin update.vcdiff result.bin 1048576
```

The AVX-512 build requires Rattle's x86-64-v4 target with VBMI, VBMI2, VNNI and VPOPCNTDQ. There is no runtime CPU selection. Use the following target only on a compatible machine.

```bash
bazel build --jobs=2 --define=vcdiff=avx512 //cli:rattle_vcdiff_avx512
bazel-bin/cli/rattle_vcdiff_avx512 original.bin update.vcdiff result.bin
```

## Verify

The quick check needs only Python. It uses live `xdelta3` and Google's `vcdiff` when available. Its report marks missing programs as `null`.

```bash
python3 oracle/run_diff.py --selftest
python3 -m unittest discover -s oracle
```

For full verification, build both reference programs at the commits in [UPSTREAM.lock](../UPSTREAM.lock). Put their executables at `build/references/xdelta3` and `build/references/vcdiff`. The runner reports paths and versions. It does not fetch tools or verify their source history.

```bash
./scripts/verify.sh             # scalar and AVX2
./scripts/verify.sh --avx512    # include AVX-512 on a compatible host
```

The script builds the programs, checks their proofs and saves the tested binaries under `build/v02/verified/`. Run `python3 scripts/check-mutations-v02.py` separately for positive and deliberately broken proof builds. Each 0.1 release executable passed 9,023 checks on Linux. The [verification notes](../docs/verification.md#release-candidate-1) cover generated patches, large files and deliberate faults. See the [benchmark instructions](../benchmarks/README.md) to repeat the timing runs.

Run `python3 scripts/package-release.py` after verification. It checks all three executables against [the reviewed hashes](../reports/v02/r4/builds.sha256) before writing the archive and its checksum to `build/v02/release/`. The [0.2.0 release record](../reports/v02/release/README.md) includes the archive digest, extracted-package tests and benchmark instructions. Use the v0.1.0 tag to reproduce the older package.

The [native desktop preview](../native/README.md) translates the Linux 0.2 decoder algorithms to Rust. From the repository root, run `python3 native/generate.py --source-root . --check` and `python3 native/schedule.py --check` to verify the pinned inputs and generated code, including in a shallow checkout. See the [desktop test record](../reports/native-v02/README.md) for the tested builds.

## Guide to the source

- [Supported features](../COMPATIBILITY.md) and [error order](../SPEC.md) describe the accepted file format. A COPY that starts in the dictionary and ends in the target is rejected. Google's decoder allows it. [The boundary cases](../corpus/rfc3284/cross_segment_copy.json) record both answers.
- [The reference](../format/src/lib.rt) and [its mathematical definition](../format/specs/Window.antt) specify window decoding. [Matches](../format/specs/Lemmas.antt) gives the shared proof contract.
- [Integers](../integers/src/lib.rt), [addresses](../addresses/src/lib.rt) and [instructions](../instructions/src/lib.rt) handle individual operations. [The decoder](../decoder/src/lib.rt) controls the windows. [Block copies](../bulk/src/lib.rt) call [verified vector routines](../wide/src/lib.rt).
- [The planner](../plan/src/lib.rt) validates a sequence of reads, inserts and repeats. [The file code](../files/src/lib.rt) executes it and [the driver](../cli/src/driver.rt) handles fallback.
- [The oracle](../oracle/run_diff.py) accepts `--corpus PATH`, `--candidate PATH`, `--xdelta3 PATH`, `--open-vcdiff PATH` and `--require-live`. The [original plan](../docs/week-1.md), [implementation order](../PORTING.md), [decisions](../DECISIONS.md) and [pitfalls](../docs/pitfalls.md) explain the work.
