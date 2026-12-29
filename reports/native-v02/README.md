# Native 0.2 preview measurements

The Rust port had the lowest geometric mean time of the programs in each desktop comparison. Individual results varied. On Windows, the native program won 12 of 20 plain file tests against Lotlab. A lead across this set does not establish a universal ranking.

[GitHub Actions run](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/actions/runs/52430810132) on [e5fe239](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/commit/e5fe239fb857bd0560c7e2d5b41d281da68dad1b) used Rust 1.101.0. Each runner compiled the Rust translation and the comparison programs for its own architecture. No decoder ran under Rosetta or WSL. The [desktop executable hashes](../../native/verified.sha256) identify the actual programs timed in the process tests. The [archive hashes](packages.sha256) cover the binaries, example, instructions and license notices together.

## File updates

Each cell gives the rival's median time divided by the native Rust program's median time, averaged geometrically over 20 updates. A ratio above 1 favors the native build. The count gives the number of updates where the native program was faster.

| Runner | Plain vs xdelta3 | Plain vs Lotlab | Checked vs xdelta3 | Checked vs Lotlab |
| --- | ---: | ---: | ---: | ---: |
| [Apple silicon](native-macos-15/verified.csv) | 1.24×, 16/20 | 1.13×, 17/20 | 1.51×, 20/20 | 1.46×, 20/20 |
| [Intel Mac](native-macos-15-intel/verified.csv) | 1.32×, 18/20 | 1.33×, 19/20 | 1.29×, 19/20 | 1.27×, 20/20 |
| [Windows x64](native-windows-2025/verified.csv) | 1.27×, 20/20 | 1.08×, 12/20 | 1.37×, 20/20 | 1.15×, 19/20 |

The [runner](../../native/measure.py) timed nine complete launches per case and format after one warmup. Each launch started with a fresh output path. The clock included Python process launch, pipe handling, decoding and file writes. It stopped before the output hash check and did not force data to persistent storage. Startup and host activity have a large effect on small patches.

## In-memory decoding

These ratios cover the same 20 plain patches. Each program decoded from memory with fresh decoder state. Four processes per case each timed seven iterations after discarding the first call. The adapters compared every output to the known file outside the timer. Full command times above include overhead that an embedded decoder avoids.

| Runner | xdelta3 | Google open-vcdiff | Lotlab rxdelta | Oxidelta |
| --- | ---: | ---: | ---: | ---: |
| Apple silicon | 3.56×, 20/20 | 4.52×, 20/20 | 3.71×, 20/20 | 3.85×, 20/20 |
| Intel Mac | 2.23×, 20/20 | 2.98×, 20/20 | 2.65×, 20/20 | 2.65×, 16/20 |
| Windows x64 | 5.16×, 20/20 | 6.08×, 20/20 | 4.98×, 20/20 | 5.55×, 20/20 |

The checked format adds an Adler-32 checksum to every window without changing instructions or literals. A negative control flips one checksum bit. A decoder that accepts the damaged patch or rejects the valid one has no speed result for that case. Google open-vcdiff rejected the checked format. The CSVs list all measured checked results separately.

The [workflow](../../.github/workflows/native.yml) pins Lotlab rxdelta 0.2.2. The [C and C++ build](../../native/compare/build.py) verifies the pinned xdelta3 and open-vcdiff source archives. The [Rust adapter](../../benchmarks/library/rust/Cargo.toml) pins Oxidelta 0.1.4. The [20 inputs](../expanded/inputs.csv) cover 14 synthetic patterns and six real version changes for SQLite, GNU Make, jq and curl. These were shared GitHub runners. Compare programs within one runner and one test mode.

## Linux comparison

The [Ubuntu file comparison](native-ubuntu-24.04/verified.csv) used a separate statically linked x86-64-v3 Rust executable against the published Linux 0.2.0 Rattle executable. The original time-one timer measured ten launches per case with transparent huge pages disabled. Rust averaged 1.34× on plain patches and 1.08× with checksums, with 14 and 12 wins respectively. The portable Linux build has a separate hash in process.json.

The earlier Mac Linux run recorded correctness only. The Windows runner used different hardware from the previous WSL2 tests. Neither comparison measures a same-machine change from virtualized Linux.

### Same machine, one CPU

On a Ryzen 9 8945HS running Linux, the Rust executable averaged 1.026× Rattle's speed on plain files and 1.070× on checked files. The Rust library reached 99.17% and 106.84% of the corresponding Rattle library speeds. The [per-input measurements](linux-local/verified.csv) include individual losses. In the slowest plain memory case the Rust port reached 73% of the Rattle speed.

Both processes ran on CPU 2. File measurements used the published scalar Rattle executable, the original time-one timer, a fresh output on tmpfs and transparent huge pages disabled. Library measurements used the Rattle scalar adapter from the release study and the same warmup and output comparison as the desktop adapters. Both series rotated the starting program over six rounds. The local Rust build used x86-64-v3, static linkage, full link-time optimization, abort on panic and overflow checks enabled. On this Ryzen the default Rust checksum uses AVX-512 VNNI after a runtime check. The default Rattle build uses AVX2 for checksums. Both use the same doubling strategy for overlapping copies. The desktop binaries use portable CPU settings.

## Verification and replay

All four hosts passed the Rust tests, the 5 GiB file and cross-boundary reads, and 480 cases with both new and existing destinations. Each files.csv contains 160 CLI results across plain patches, checksummed patches and xdelta3 patches with application headers. They include one-byte-short limits and bad checksums. The Linux jobs also ran one million generated window trials, 98,400 independent reference records across three APIs, Miri, AddressSanitizer and a ThreadSanitizer check of the parallel writer. These tests give evidence for the Rust translation. The Rattle proofs apply to the original Rattle code.

To recompute the desktop medians from the raw samples, run the following from the repository root. Substitute the appropriate runner directory. Each file contains the original nanosecond samples, the input hash and the expected output hash. The accompanying JSON files list the program fingerprints.

```sh
d=reports/native-v02/native-macos-15
python3 native/recheck.py "$d/memory.csv.gz" "$d/process.csv.gz" --out /tmp/native-medians.csv
cmp "$d/verified.csv" /tmp/native-medians.csv
```

For Ubuntu, add `"$d/linux.csv.gz"` to the input list before comparing. The Linux proof and release records remain in [the 0.2 report](../v02/release/README.md).

The [local CLI replay](../../native/cases.py) covered 72 fixtures, 11,488 single-bit changes and 885 more decoder cases. Another 8,306 cases forced the small-input path across its size threshold. The [public fixture run](linux-local/public.csv) matched 361 expected outcomes, covering 304 unique input and answer combinations. It lists translated and projected fixtures separately from original patches.
