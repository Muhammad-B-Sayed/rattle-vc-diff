# VCDIFF file decoding on Linux

On December 26, 2026, our local build had the lowest median time against the competing programs on **19 of 20 workloads**. We compared 23 rival configurations and kept the previous Rattle build as a baseline. The order of the median winners was the same in both series. The three independent updates exposed a loss on curl. A one-CPU check also reversed the Make result.

The defensible claim is that this build won 19 of these 20 comparisons on this machine, with warm files in RAM and normal CPU access. The field includes multiple modes of some libraries. Our test build is local. We did not establish public availability, universal leadership or an independent audit.

## GNU Make 4.4 to 4.4.1

| File command | Median ms | 95th percentile ms |
|---|---:|---:|
| Current Rattle | 9.020 | 9.922 |
| Lotlab rxdelta 0.2.2 | 10.159 | 10.571 |
| Previous Rattle | 11.855 | 12.439 |
| Oxidelta file | 12.190 | 13.097 |
| Oxidelta memory | 12.352 | 12.920 |
| xdelta-rs 0.1.0 | 22.033 | 23.197 |

The new build used 23.9% less time than the prior build in the same run. It saved 26.0% against the faster Oxidelta mode and 27.0% against the memory mode that defined the [earlier 2.7% lead](../performance.md). We added a faster competitor, [Lotlab](https://github.com/Lotlab/rxdelta3/blob/dbb73e32813c69468e7a19708f2c3e7f6065c4bb/src/lib.rs#L61). Rattle saved 11.2% against Lotlab and won all 40 paired rounds here. The paired resampling interval for the time saved was about 10.2% to 12.8%.

Large fallback jobs can prepare output pages while reading the source. Separate reads use explicit offsets and distinct parts of a buffer. We also cache scattered reads, pack the specific ranges needed by later copies, and allow nearby reads to run in either direction. A worker refusal selects serial work. On this host, the default command can use three OS threads in total. The algorithm for decoding into a caller's buffer remains serial.

## The cost of parallel work

A separate [resource check](../../benchmarks/make-check.py) measured the same GNU Make input with a small C launcher. It has its own warm-up, timing and competitor order, so compare numbers within this table. Values are milliseconds. CPU time sums work across threads. Btrfs tests write normal files and do not wait for durable storage.

| Setup | Samples each | Rattle | Lotlab | Oxidelta file | Rattle CPU | Lotlab CPU |
|---|---:|---:|---:|---:|---:|---:|
| RAM, default | 40 | 8.86 | 9.85 | 11.87 | 12.66 | 9.70 |
| RAM, one CPU | 40 | 10.95 | 9.09 | 11.24 | 10.79 | 8.95 |
| Btrfs, default | 25 | 7.24 | 7.32 | 9.98 | 10.50 | 7.23 |
| Btrfs, one CPU | 25 | 8.90 | 6.77 | 9.13 | 8.72 | 6.62 |
| Btrfs, requested eviction | 20 | 23.48 | 33.52 | 38.80 | 13.67 | 10.25 |

The warm Btrfs difference is only 1.1%. Treat it as a tie. The new build used about 45% more CPU time than Lotlab there. On one CPU Lotlab won on both filesystems. The eviction run asked Linux to release just the two input files from cache before each measurement. It does not guarantee cold disk access. The median peak resident sizes on warm RAM-backed files were 17.6 MiB for Rattle and 17.7 MiB for Lotlab. These figures exclude kernel file cache. [Resource summary](make-resources.csv) and [all resource samples](make-samples.csv).

## Main comparison

All times are median milliseconds. Lower is better. The time saved and paired wins compare the new build to the fastest rival on that row. Negative values mean it took longer. The old build is excluded from the rival count. The old build was 0.02 to 0.04 ms quicker on four short cases. The SQLite ZIP difference is too small to call confidently.

### Unseen during tuning

| Workload | Rattle | Before | xdelta-rs | Fastest rival | Rival time | Time saved | Wins |
|---|---:|---:|---:|---|---:|---:|---:|
| GNU Make 4.4 | 10.425 | 13.110 | 36.623 | lotlab-rust | 12.669 | 17.7% | 40/40 |
| jq binary | 5.126 | 5.981 | 15.935 | oxidelta | 6.497 | 21.1% | 40/40 |
| curl archive | 24.168 | 31.420 | 46.361 | lotlab-rust | 18.107 | -33.5% | 0/40 |

The inputs were the GNU Make 4.3 to 4.4 tar files, the jq 1.7.1 to 1.8.0 Linux x86-64 executables, and the curl 8.10.1 to 8.11.0 tar files. No measured answer from these three cases informed the tested code. We kept the curl loss in the results. Lotlab maps its inputs and writes one window at a time. This build still uses full buffers for some dense multi-window patches. The measurements do not isolate the exact cause of the gap.

### Original seven and additional development cases

| Workload | Rattle | Before | xdelta-rs | Fastest rival | Rival time | Time saved | Wins |
|---|---:|---:|---:|---|---:|---:|---:|
| Small edits | 0.947 | 0.964 | 1.618 | lotlab-rust | 1.539 | 38.5% | 40/40 |
| Variable edits | 4.311 | 4.313 | 8.514 | north-rust | 7.640 | 43.6% | 40/40 |
| Fixed edits | 4.152 | 4.202 | 8.669 | north-rust | 7.672 | 45.9% | 40/40 |
| Repeated pattern | 2.767 | 2.832 | 9.893 | hpatchz | 8.043 | 65.6% | 40/40 |
| Partial output | 0.548 | 0.529 | 0.832 | xdelta-rs-git | 0.811 | 32.4% | 39/40 |
| Rearranged blocks | 3.164 | 3.137 | 8.240 | lotlab-rust | 6.722 | 52.9% | 40/40 |
| Large edits | 13.669 | 13.809 | 22.097 | lotlab-rust | 18.900 | 27.7% | 40/40 |
| Scattered reads | 7.202 | 8.854 | 15.292 | lotlab-rust | 9.007 | 20.0% | 39/40 |
| Chained copies | 4.457 | 4.467 | 9.734 | lotlab-rust | 6.595 | 32.4% | 40/40 |
| Large insert | 4.826 | 6.780 | 12.859 | lotlab-rust | 7.254 | 33.5% | 40/40 |
| Tiny inserts | 0.873 | 0.850 | 1.990 | oxidelta | 1.470 | 40.6% | 40/40 |
| SQLite source | 6.886 | 8.357 | 10.269 | lotlab-rust | 8.200 | 16.0% | 40/40 |
| SQLite ZIP | 3.170 | 4.376 | 5.611 | lotlab-rust | 3.307 | 4.1% | 30/40 |
| Paired operations | 1.660 | 1.617 | 21.696 | oxidelta | 2.064 | 19.5% | 37/40 |
| Copy then insert | 6.019 | 6.110 | 9.803 | lotlab-rust | 6.431 | 6.4% | 32/40 |
| Scatter then reuse | 7.694 | 9.235 | 15.402 | lotlab-rust | 9.125 | 15.7% | 40/40 |
| GNU Make 4.4.1 | 9.020 | 11.855 | 22.033 | lotlab-rust | 10.159 | 11.2% | 40/40 |

The first 17 input hashes match the earlier comparison. The [workload descriptions](../performance.md) cover the artificial stress cases and SQLite updates. The 17 were used for development. None of the results measures encoding, a persistent library process, compression ratio, power use or every VCDIFF extension.

## Checks and reproduction

- Linux 7.3.10-6-omarchy, AMD Ryzen 9 8945HS, 16 logical CPUs. The default x86-64-v3 executable had SHA-256 `7dcaa70385e7711122ed16dfdf14adb5ec47025acdc58f2e4eaa429f53343912`. The last verification build produced the same bytes. See [proof and file checks](../../docs/verification.md).
- We ran one file command at a time, with warm tmpfs files, idle I/O priority and CPU niceness 15. Input generation and file comparison were outside the timer. Each process started fresh. Commands received an absent destination and no output-size hint. They used their usual file handling. The CPU and memory monitor did not pause the timed series.
- Two series used opposite workload order and shuffled the programs each round. Each series excluded one warm-up and measured 20 runs per eligible command. Of the 500 program and workload combinations, 489 passed the probe. The tested vcdiff-decoder 1.0.0 adapter exited unsuccessfully on 11 inputs. It has no timings there. Every one of the 19,560 timed outputs matched the expected bytes. The separate seven-command resource suite added 1,050 timed checks.
- The [paired comparison](pairing.csv) resamples matching round numbers within each series 3,000 times, with replacement, then recomputes the ratio of medians. The 2.5% and 97.5% bounds are descriptive. The rival is held fixed after selection. This is not an adjustment for searching multiple programs and workloads, and repeated runs on one host cannot predict performance on every machine.
- See [release search and exclusions](releases.md), [short screening](screen.csv), [program arguments and hashes](programs.csv), [input hashes](inputs.csv), [all timings](timings.csv), [series one](round1.csv), [series two](round2.csv) and [reproduction instructions](../../benchmarks/README.md). The screening used an intermediate Rattle build. The 40-round comparison used the verified final executable.
