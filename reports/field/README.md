# Five more VCDIFF decoders, December 27, 2026

The [original comparison](../rc1/README.md#wider-field) included 26 rival configurations. Five additional decoders qualified on all 20 patches. That brings the total to **31 rival configurations**. Different versions and modes of a program can count separately. Lotlab ran again as a point of comparison and counts once.

Thirty configurations produced correct files on all 20 patches. One original configuration produced correct files on nine patches. A program had to return the correct bytes to qualify on a given patch. Rattle VCDIFF had the lowest median time on every patch among the programs that qualified on this Linux machine.

## Fresh measurements

The ratios divide the rival's median time by Rattle's median time per patch, then take the geometric mean over all 20 patches. A value of 2 means Rattle took half as long. Each group ran both the published Rattle executable and the same Lotlab binary used in the original comparison. The groups ran separately.

| Additional decoder | Language | Patches decoded | Rattle relative speed | Lower median for Rattle |
| --- | --- | ---: | ---: | ---: |
| [RetroArch](https://github.com/libretro/RetroArch/blob/69d936201c48d3e8bd29ab0d399acfd47ab8edab/libretro-common/encodings/encoding_vcdiff.c) | C | 20 | 1.71× | 20/20 |
| [Zaza](https://github.com/braheezy/zaza/blob/2eaf4803f8515cc79ef0551278d9ba076d48e758/src/patches/xdelta.zig) | Zig | 20 | 1.73× | 20/20 |
| [gow-pc-port](https://github.com/danielalves96/gow-pc-port/blob/bb726c658de6381d17ff4830fd7e8110d3a5d58b/RustPortPS2/crates/ps2-tools/src/xdelta.rs) | Rust | 20 | 2.59× | 20/20 |
| [ladxhd-vita](https://github.com/vogtmh/ladxhd-vita/blob/83ce0fb9b24402636afd553fedfb05a83a6af757/importer/src/vcdiff.rs) | Rust | 20 | 3.91× | 20/20 |
| [Lantern](https://github.com/Lantern-Emu/Lantern/blob/af2af862667d575c16205299b73864ed43eb9317/src/vcdiff.rs) | Rust | 20 | 4.41× | 20/20 |
| [multigalaxy1](https://github.com/msork/multigalaxy1/blob/20e77c780f726c7f12c44df902746d6991e663c8/crates/multigalaxy-patch/src/vcdiff.rs) | Rust | 0 | Excluded | No timings |

The multigalaxy1 module supports a restricted profile. Its decoder returned an error on each input and the adapter exited. None counted as a speed win. The five other decoders produced the expected file on all 20 inputs.

## Closest case

The generated `pairs` patch contains many short inserts and copies. The first 20 rounds gave Rattle only a 4.7% speed advantage over Zaza. In a [separate 200-round repeat](repeat-summary.csv), median times were 1.492 ms for Rattle, 1.573 ms for RetroArch, 1.668 ms for Zaza and 2.136 ms for Lotlab. RetroArch beat Rattle in 81 individual rounds and Zaza beat it in 54. A lead of this size can change with hardware, system settings or timing noise.

## Results and method

| Test | Median times | All rounds |
| --- | --- | --- |
| Rust decoders | [Summary](race-summary.csv) | [Timings](race-runs.csv) |
| C and Zig decoders | [Summary](ccrace-summary.csv) | [Timings](ccrace-runs.csv) |
| Closest patch, 200 more rounds | [Summary](repeat-summary.csv) | [Timings](repeat-runs.csv) |

The input hashes matched the [original 20 patches](../expanded/inputs.csv). The closest patch used the same input as the original `pairs` case.

The command-line tests used the published [benchmark runner](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/blob/v0.1.0/benchmarks/race.py) on the same Ryzen 9 Linux machine, with warm files on tmpfs, access to all 16 logical CPUs, low priority, a correctness probe, one excluded warmup, randomized order and byte comparisons outside the clock. Seeds were 271226, 273281 and 274774. The C and Zig adapters map the two input files and write the decoded bytes. The Rust adapters use the modules' native file API where available and read the files into memory for slice APIs. These are local command-line adapters around the original decoding code. Different adapters, modes, hardware or workloads can give different rankings. No application startup, downloads or installation time was measured.

Tools were Rust 1.101.0 with optimization level 3 and one code generation unit, GCC 16.2 with -O3 and single-job LTO for RetroArch, and Zig 0.16.0 ReleaseFast with the original 64 MiB Zaza output limit. The Rattle binary hash starts with 4a8e1824 and Lotlab with 65b7986e. Both match the [original report](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/blob/v0.1.0/reports/rc1/programs.csv). The timed commands are local experiments. No competitor binaries are distributed here.
