# Patching files with independent windows

December 26, 2026 on the Geekom, a Ryzen 9 8945HS running Linux. The numbers here measure the elapsed time to apply an uncompressed VCDIFF patch. They include starting the tool, reading the files, decoding and writing the result. They exclude patch creation, network transfer and flushing to durable storage.

Rattle had the lowest median time among the four tools in all eight release updates. Against xdelta3 and Open-VCDIFF, it won 40 of 40 rounds each. Against Lotlab, it won 38 of 40. The two losses came on Go, where the median difference was under 1 ms. On Linux 6, Rattle saved 28.4% of the time compared with Lotlab under normal scheduling and 3.2% on one CPU.

## How the build changed

The Linux 6.12.1 to 6.12.2 update produced 1,546,291,200 bytes from a 2,866,431-byte patch. Its 185 windows have 1,121,020 instruction bytes in total. The old 128 KiB planning budget ran out. That sent the update through the in-memory decoder, which held both complete files at once.

The new [planner](../../plan/src/lib.rt) allows a larger budget for small patches on large sources. It still checks the entire patch before opening the output. Where each window depends only on the source and its own output, up to three workers fill separate file ranges. They keep a buffer per worker. Reading ahead lets one read cover several copies interrupted by small edits. Only bytes at the requested offset can be reused. See [proof scope](../../PROOF_SCOPE.md) and [tests of deliberately incorrect versions](../../docs/verification.md#independent-windows).

## Main comparison

These [20 inputs](../expanded/inputs.csv) mix software releases with constructed tests. We used them during development. Each program had 20 measured runs per input across two passes in opposite order. We shuffled program order within each round. A separate one-CPU run used Rattle, Lotlab and the previous Rattle build.

| Comparison | Relative speed of Rattle | Time saved | Lower median on | Quicker paired runs |
|---|---:|---:|---:|---:|
| xdelta3 3.3.0 | 2.92× | 65.8% | 20 of 20 | 400 of 400 |
| Google Open-VCDIFF 0.8.4 | 5.39× | 81.4% | 20 of 20 | 400 of 400 |
| xdelta-rs | 2.77× | 63.9% | 20 of 20 | 399 of 400 |
| Lotlab | 1.73× | 42.3% | 20 of 20 | 400 of 400 |
| Lotlab, one CPU | 1.75× | 42.9% | 20 of 20 | 400 of 400 |

For curl, Rattle took 14.79 ms, xdelta3 took 30.67 ms and Open-VCDIFF took 70.80 ms. On one CPU Rattle took 15.15 ms compared with Lotlab's 18.09 ms. The new large-file path did not apply to the 20 main inputs. Compared with the [previous build](../public/speed.md) in the same run, the current build took 1.0% longer overall with normal CPU settings and 0.2% longer on one CPU.

For each input, divide the competing median time by Rattle's median time. The geometric mean gives each input equal weight. Time saved is one minus the reciprocal of that mean. The results apply to this computer and these workloads. Some cases stress one operation, such as generating repeated text. Their ratios can be much larger than those on real updates.

- [Main timings](normal-times.csv) and [all rounds](normal-runs.csv)
- [One-CPU timings](pinned-times.csv) and [all rounds](pinned-runs.csv)
- [Commands and binary hashes](programs.csv) and [all three checked builds](builds.sha256)

## Release measurements

These runs use the same [eight pairs of uncompressed release archives](../public/corpora.csv) as the earlier comparison. We regenerated the patches with the pinned xdelta3 encoder and verified the hashes of the source, patch and target. We passed the same 2 GiB output ceiling for every patch to Rattle and Google. No decoder received the correct answer length. We compared each output to the original target, including the excluded warm-up.

Linux 6 was the reason for this change. In the [earlier comparison](../public/release-times.csv), Rattle took 686.69 ms against Lotlab's 618.87 ms. In the new comparison, Rattle took 455.64 ms against 636.12 ms, a 28.4% reduction in elapsed time relative to Lotlab. Rattle's peak resident memory fell from 2,958.6 MiB in the earlier run to 54.9 MiB. Lotlab used 1,483.2 MiB in the new run.

Parallel work has a cost. On Linux 6, Rattle consumed 1,145 ms of CPU time across its threads compared with 631 ms for Lotlab. The wall clock measures how long the user waits. CPU time counts work on each thread. Linux peak resident memory includes mapped file pages and excludes the separate filesystem cache. It does not measure private allocated memory alone.

The Go result is effectively a tie. Rattle took 250.59 ms and Lotlab took 251.55 ms. Rattle won three of five rounds. A lead under one millisecond here is smaller than the variation between runs.

| Release | Rattle ms | Lotlab ms | xdelta3 ms | Google Open-VCDIFF ms |
|---|---:|---:|---:|---:|
| curl | 15.33 | 17.61 | 31.48 | 70.57 |
| FFmpeg | 47.34 | 54.33 | 99.92 | 252.29 |
| PostgreSQL | 90.55 | 104.48 | 182.17 | 517.28 |
| Go | 250.59 | 251.55 | 400.84 | 1,372.80 |
| TensorFlow | 155.22 | 173.97 | 288.08 | 885.24 |
| GCC | 782.58 | 1,123.23 | 1,969.20 | 4,910.48 |
| Linux 5 | 1,539.79 | 2,412.75 | 4,210.03 | 10,696.38 |
| Linux 6 | 455.64 | 636.12 | 849.63 | 3,447.13 |

Across these eight releases, the relative speed of Rattle was 2.07× against xdelta3, 5.89× against Google Open-VCDIFF and 1.23× against Lotlab. Each median excludes round zero and includes five fresh processes. See the [release summary](release-times.csv) and [raw measurements](release-runs.csv).

## Linux 6 under other CPU and memory settings

| Setting | Measured rounds | Rattle ms | Lotlab ms | Previous Rattle ms | Wins against Lotlab |
|---|---:|---:|---:|---:|---:|
| One CPU | 11 | 627.99 | 648.89 | 743.85 | 11 |
| Large memory pages disabled | 5 | 465.26 | 629.51 | 1,276.68 | 5 |

The one-CPU run restricted all programs to CPU 0. The other run allowed normal CPU scheduling and disabled transparent huge pages for the benchmark processes only. Neither setting changed the rest of the machine. See the [one-CPU summary](single-times.csv) and [rounds](single-runs.csv), and the [ordinary-page summary](ordinary-times.csv) and [rounds](ordinary-runs.csv).

## Reproducing the result

The [commands](../../benchmarks/README.md#independent-windows) use warm files, CPU niceness 15 and idle I/O priority. For the 20 main tests, inputs and outputs were on tmpfs. Release inputs were on Btrfs and outputs on tmpfs. Rattle can use up to three threads under normal scheduling. The programs ran one after another, with a byte comparison after each timed run. We excluded a main series interrupted by system load and repeated the series. The [file checks](file-checks.csv) record the hashes for all eight release inputs and all three Rattle builds. These timings do not establish which tool is fastest on other computers, cold storage or other patch formats.
