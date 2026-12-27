# File decoder results, December 26, 2026

See the [expanded comparison](expanded/README.md) for the later build, a wider field, three unseen updates and single-CPU measurements. The figures below describe the earlier build.

One default Rattle executable had the lowest median time on all 17 workloads, including the three real software updates. On the seven original workloads, xdelta-rs took 1.55 to 3.48 times as long. The geometric mean of those seven time ratios was 2.06.

xdelta-rs was the quickest competitor on two original cases. North's Rust file decoder led the other competitors on four and HDiffPatch on one. Oxidelta and HDiffPatch were particularly competitive on the mixed instructions in the Make update. These are local results on one machine with warm files. They do not establish a universal speed ranking.

All times below are median **milliseconds**, lower is better. Time saved compares Rattle with xdelta-rs. The fastest rival column shows the fastest competing configuration, including xdelta-rs when it led the field. Old Rattle is the pre-change default executable with its original automatic buffer growth.

## Original file comparison

| Workload | Rattle | xdelta-rs | Time saved | Fastest rival | Its time | Old Rattle |
|---|---:|---:|---:|---|---:|---:|
| Small changes, 1 MiB | 0.926 | 1.670 | 44.5% | north-rust | 1.666 | 1.739 |
| Variable edits, 8 MiB | 4.279 | 8.489 | 49.6% | north-rust | 7.819 | 13.733 |
| Fixed edits, 8 MiB | 4.262 | 8.613 | 50.5% | north-rust | 7.543 | 10.665 |
| Repeated pattern | 2.895 | 10.065 | 71.2% | hpatchz-mem | 8.284 | 9.436 |
| Extract 256 KiB | 0.559 | 0.888 | 37.1% | xdelta-rs | 0.888 | 4.445 |
| Reorder and repeat | 3.286 | 8.413 | 60.9% | north-rust | 8.368 | 10.321 |
| Large edits, 32 MiB | 14.344 | 22.173 | 35.3% | xdelta-rs | 22.173 | 49.073 |

The base files and patches match all seven input hashes from the earlier Rust comparison. Edits change one region per 4 KiB page. The partial test copies 256 KiB out of 8 MiB. The repeated pattern expands a seven-byte seed to 8 MiB. The mixed case shuffles source ranges and switches between copied and repeated bytes.

## Stress tests

| Workload | Rattle | xdelta-rs | Time saved | Fastest rival | Its time | Old Rattle |
|---|---:|---:|---:|---|---:|---:|
| Scattered reads | 9.052 | 15.446 | 41.4% | oxidelta-memory | 10.805 | 10.983 |
| Chained copies | 4.511 | 9.878 | 54.3% | go-godelta | 8.091 | 11.394 |
| One large insert | 6.789 | 13.301 | 49.0% | hpatchz | 8.478 | 10.071 |
| Tiny inserts | 0.885 | 1.979 | 55.3% | oxidelta | 1.517 | 1.684 |
| Paired operations | 1.581 | 21.868 | 92.8% | oxidelta | 2.034 | 1.828 |
| Copy then insert | 6.182 | 9.854 | 37.3% | go-godelta | 8.017 | 11.414 |
| Scatter then reuse | 9.456 | 15.593 | 39.4% | oxidelta-memory | 10.987 | 11.080 |

Scattered reads shuffle 16,384 source blocks. The final scatter test also copies from earlier output. The two chained-copy cases use different repeat distances. One ends with a copy, the other adds one more byte afterward so the last-copy shortcut cannot run. Tiny inserts are an artificial extreme. The paired case mixes 49,152 short inserts with short source copies using twelve different double opcodes. Its large speedup is specific to a workload that charges file-based decoders for thousands of small reads.

## Real software updates

| Workload | Rattle | xdelta-rs | Time saved | Fastest rival | Its time | Old Rattle |
|---|---:|---:|---:|---|---:|---:|
| SQLite source | 8.378 | 10.185 | 17.7% | xdelta-rs | 10.185 | 14.707 |
| SQLite ZIP | 4.427 | 5.835 | 24.1% | haritos-rust | 5.380 | 5.131 |
| GNU Make archive | 12.185 | 22.142 | 45.0% | oxidelta-memory | 12.526 | 17.265 |

We used [SQLite's published archives](https://www.sqlite.org/getthecode.html) for 3.49.1 and 3.50.4, both as the source file and as the complete ZIP. The [GNU Make archives](https://ftp.gnu.org/gnu/make/) compare versions 4.4 and 4.4.1 after gzip decompression. The pinned xdelta3 encoder made the patches with compression, application headers and checksums disabled.

The [first Make comparison](first-make.csv) was a separate test after tuning on the other workloads. Rattle took 22.98 ms, xdelta-rs about 22 ms and Oxidelta 12.47 ms. The first window had 27,309 source copies with 22,834 jumps. Switching densely mixed patches to direct in-memory execution brought Rattle to 12.185 ms. The final suite includes that change. All 17 workloads have now informed development. Treat small gaps as close results and test new files before making a release claim.

The closest result was GNU Make. Our median was 2.7% below Oxidelta's in-memory mode. A separate single-run check of the saved replay kit put Oxidelta's file mode ahead of us, 12.03 ms to 12.34 ms. The order can flip on individual runs.

## Method and limits

- Linux 7.3.10-6-omarchy, Ryzen 9 8945HS. RAM-backed temporary files, warm cache, one process at a time at low priority. No benchmark was paused by the load monitor. We did not pin a core or clear system caches.
- Two series with seeds 89110 and 89111 used opposite workload order and shuffled program order each round. A successful byte-for-byte check qualified a command for each case. Each series then ran one excluded warm-up and 20 timed samples per qualifying program. The clock ran from just before process launch through exit. Every timed output matched byte for byte. The 12,600 measured runs exclude warm-ups and failed probes. vcdiff-decoder 1.0.0 exited unsuccessfully on eight of the 17 probes. The records keep those failures and assign no time to them.
- There were 29 competitor configurations in the [initial screening](screening.csv), some alternate modes of one library. We selected 16 for the long comparison, including the top six screening entries for each original case. Every command received the same input bytes and an absent destination. We supplied no output length to Rattle. The two old Rattle variants are separate baselines.
- The Rust adapter used the library file APIs when available. xdelta-rs includes temporary-file replacement in its time. Rattle checks a patch before truncating its destination and writes directly. A write failure can leave a partial file. There was no disk flush requirement. Linux range-copy behavior depends on the filesystem. Cold disks, startup-free library calls, other processors and different files can rank differently.
- The proved planner and the in-memory decoders share the [reference](../PROOF_SCOPE.md). File operations have separate tests. These results do not measure proof checking, encoding speed, patch size efficiency or the isolated speed of individual vector instructions.

## Data and reproduction

[Run the benchmark](../benchmarks/README.md) or inspect the [implementation comparison](research.md). The [command arguments and binary hashes](programs.csv) distinguish modes. The [input hashes](inputs.csv) identify the workload bytes. [All medians and 95th percentiles](timings.csv) include failed probes with zero samples. [First series](round1.csv) and [second series](round2.csv) contain every elapsed time. Round zero is the excluded warm-up. The reported 95th percentile is sample 38 of 40 in sorted order.
