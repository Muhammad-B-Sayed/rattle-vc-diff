# File decoder timings on the Geekom

December 26, 2026. The [verified scalar executable](programs.sha256) had the lowest median elapsed time on all 20 development cases in two separate comparisons. This is a result for one Linux machine. We used these inputs during tuning. [Eight additional release updates](#additional-release-pairs) included a loss to Lotlab on Linux 6. The extra release tests and a run without large memory pages are separate checks.

| Test | Rattle | Previous build | Quickest competitor | Time saved |
|---|---:|---:|---:|---:|
| curl, one CPU | 15.00 ms | 30.87 ms | Lotlab 18.12 ms | 17.2% |
| curl, default | 14.86 ms | 24.91 ms | Lotlab 18.74 ms | 20.7% |
| GNU Make, one CPU | 6.08 ms | 11.35 ms | Lotlab 9.50 ms | 36.0% |
| GNU Make, default | 6.35 ms | 9.19 ms | Lotlab 10.07 ms | 36.9% |

The one-CPU comparison included Lotlab and the previous Rattle build. Rattle beat Lotlab in 800 of 800 paired measurements. Its closest lead by median was 17.2% on curl. The broad run used normal CPU affinity and 23 outside configurations. The smallest lead was 20.7% over Lotlab on curl. Rattle won 399 of the 400 paired rounds against the quickest outside configuration on each row. The previous build still won some individual measurements. See the [full comparison](comparison.csv).

The [next build](../updates/README.md) changes how Rattle handles a large file with many small edits. The measurements here describe the earlier executable. Across these 20 cases the geometric mean of each competitor's median time divided by Rattle's was 2.98 for xdelta3 and 5.51 for Google Open-VCDIFF. The eight extra release pairs averaged 1.96 for xdelta3. This earlier release run omitted Google.

## Why curl got faster

The curl 8.10.1 to 8.11.0 patch uses three windows. Each can refer to almost the entire 24 MB source. Planning the first two cost time that the previous tool threw away when the third exceeded the instruction budget. A diagnostic run forced the ordinary decoder to start immediately. That saved roughly 2.5 ms in the default RAM-backed test. It still lost to Lotlab. This diagnostic used a changed patch and is excluded from every head-to-head result.

Most remaining time went into Linux memory handling. In a separate file-copy test, the old flat buffers incurred about 11,762 minor page faults on curl. Reserving nearly 2 MiB per chunk, including the final short chunk, reduced that to about 56. These faults are occasions when Linux has to make a memory page available, even if nothing has to be read from disk.

The final version grows a single buffer after the initial reservation. This keeps the same proved decoder, including byte-by-byte overlap semantics. It avoids special cases at chunk boundaries. It also skips building a file plan when a long address section makes reading the source once worthwhile. For an explicitly sized large job, preparing the destination while reading the source can avoid several decodes of progressively larger prefixes. This costs memory. See the [bounds and proof scope](../../PROOF_SCOPE.md).

## Limits of the speed result

The [separate resource check](resources.csv) used a small C timer. On one CPU with warm Btrfs files, median minor faults on curl fell from 12,768 to 180. Rattle took 9.08 ms and Lotlab took 11.10 ms. The RAM-backed timings were 14.50 ms versus 17.37 ms. The default build may use three threads, so elapsed time alone does not measure CPU work.

**Large pages matter.** With transparent huge pages disabled for just the benchmark processes, Rattle lost curl in both modes. On one CPU it took 28.76 ms versus 17.42 ms on RAM-backed files and 23.10 ms versus 10.96 ms on Btrfs. No system setting changed. Whether the allocator and kernel can supply large pages depends on the host and available memory. This rules out an unconditional fastest-decoder claim.

## Measurement details

The computer was a Ryzen 9 8945HS running Linux 7.3.10-6-omarchy with 16 logical CPUs. Linux transparent huge pages were set to `madvise`. The same [inputs](../expanded/inputs.csv) and [competitor builds](programs.csv) ran in fresh processes, sequentially, at CPU niceness 15 and idle I/O priority. The benchmark used warm tmpfs files and included program start, reading, decoding, writing and closing. It did not wait for durable storage. The machine remained available for other work. No build or bulk verification ran alongside the timed series. We discarded interrupted runs and repeated them after the system settled. The final reverse pass of the broad comparison ran in four groups of five, with seeds 13322, 13327, 13332 and 13337. The forward pass used seed 13321. The single-CPU passes used 13321 and 13322.

Two passes used opposite case orders and shuffled program order each round. We excluded the first warm-up in each series. The one-CPU comparison used 40 observations per program and case. The broad comparison used 20. All 489 eligible combinations out of 500 passed byte comparisons. Eleven commands for vcdiff-decoder exited during the initial checks and received no timing. Time saved means one minus the ratio of medians. Program configurations include different modes and versions of some projects.

- [Single-CPU results](single-timings.csv) and [individual measurements](single-runs.csv)
- [Broad results](all-timings.csv) and [individual measurements](all-runs.csv)
- [Focused resource measurements](resource-runs.csv), 36 measured rounds per normal setup and 16 without large pages
- [Prior-build control](curl-tmpfs.csv) and [file-copy experiment](pages-curl-disk.csv). These have separate [program hashes](probe-programs.sha256).
- [Reproduction commands](../../benchmarks/README.md) and [public fixture coverage](README.md)


## Additional release pairs

The [file collections](README.md) also include eight actual release updates. These are separate from the 20 cases above. We used them to investigate loading large files before the final timed run. All programs used the same earlier and later tar files. The script checked each output byte, excluded a warm-up and measured five fresh processes per program. The source and patch were warm disk-backed files and output went to tmpfs. We timed each pair separately with seed 18044 and discarded any run interrupted by pressure. The caller supplied a fixed 2 GiB ceiling to Rattle for every case. Neither the command nor the timing code supplied the exact target length.

An [earlier build](size-control.csv) with SHA-256 `f1422f6b9e6bac26cf41c9e034442bda309307aaee72b210fd6dec3366727144` got much slower when the ceiling exceeded the correct result length. For example, FFmpeg took 47 ms given the answer length but 107 ms with a 2 GiB ceiling. The final version counts declared sizes from the patch within that ceiling. A large reservation also requires a comparable source. A failed reservation can fall back to the usual buffer growth. The exact-size control used five measured rounds, and the fixed-limit control used three.

| Release | Rattle ms | Lotlab ms | xdelta3 ms | Rattle peak MiB | Lotlab peak MiB |
|---|---:|---:|---:|---:|---:|
| curl | 15.45 | 18.44 | 32.20 | 52.7 | 34.1 |
| ffmpeg | 48.70 | 57.22 | 100.86 | 158.3 | 83.5 |
| postgresql | 92.69 | 112.45 | 190.47 | 296.9 | 154.0 |
| go | 256.10 | 263.94 | 407.95 | 941.4 | 497.4 |
| tensorflow | 160.85 | 183.38 | 293.99 | 522.6 | 258.4 |
| gcc | 773.41 | 1,160.76 | 1,980.96 | 1,702.4 | 865.7 |
| linux5 | 1,524.51 | 2,427.06 | 4,246.38 | 2,491.7 | 1,240.2 |
| linux6 | 686.69 | 618.87 | 813.54 | 2,958.6 | 1,483.3 |

Rattle had a lower median than xdelta3 in eight cases and Lotlab in seven. Lotlab won the Linux 6.12.1 to 6.12.2 update by 68 ms and used about half as much memory. The Go comparison was close, with a 3% difference. In a separate Linux 6 experiment, a larger plan budget cut peak memory to about 39 MiB. The two runs took 793 and 795 ms while other checks were running. We kept the original budget. That experiment needs an isolated repeat before drawing a speed conclusion. The direction of the result was the same in all five rounds for every pair. Five runs on one host cannot establish a small difference with confidence. Peak memory is the median maximum resident set reported by Linux, excluding the system file cache. [Summary](release-times.csv) and [individual timings](release-runs.csv).
