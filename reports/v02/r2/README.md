# Linux 0.2, second candidate

R2 is a development build. The [program hashes](builds.sha256) distinguish it from the [first candidate](../README.md). The native previews still implement the 0.1 profile.

The first candidate often waited for many small reads on a cold disk. R2 asks Linux to fetch the next part of a large dictionary while the decoder works. It limits the request to new ranges, skips small outputs and still reads every required byte explicitly. It also avoids allocating a queue when the entire source range is already in memory. A checked patch that needs only a small slice of a larger source can now skip the full file read.

## What passed

- [Verified builds](checks/proof-and-cli.txt) for scalar, AVX2 and AVX-512. All three passed 72 profile cases and 11,488 single-bit changes each. The [proof scope](../../../PROOF_SCOPE.md) separates the decoder and its checked helpers from file operations and scheduling. The in-memory algorithm and proofs are unchanged since R1, so the [library measurements](../evidence/library-summary.csv) apply to that same code. The [mutation run](checks/mutation-results.txt) caught all 15 changes in its test set.
- [98,304 randomized checks](checks/random.txt) across 16,384 new seeds. All 256 instruction codes appeared. [28,500 package checks](checks/package.txt) ran after extraction. Each executable [reconstructed 65 GiB](checks/large.txt) byte for byte and preserved the old file when one byte short.
- [361 public test rows](checks/public-scalar.csv) per binary. The scalar, [AVX2](checks/public-avx2.csv) and [AVX-512](checks/public-avx512.csv) results include 106 original files accepted directly, up from 38 on version 0.1. An expected rejection counts as a correct result. Converted fixtures are separate.
- All three passed [108 release-pair checks](checks/hold-scalar.json) apiece on SQLite, gzip and curl. These pairs were held out for R1 and replayed for R2. Each binary also passed 58 checks of window order and output handling plus [12 read-ahead checks](checks/read-ahead.txt) with holes and backwards jumps.
- Every executable matched the exact target on [20 smaller inputs](checks/matrix-inputs.csv) and [eight releases](checks/matrix-medium.csv) in three forms. The [largest three](checks/matrix-large.csv) have separate fresh xdelta3 logs for [GCC](checks/matrix-xdelta-gcc.csv), [Linux 5](checks/matrix-xdelta-linux5.csv) and [Linux 6](checks/matrix-xdelta-linux6.csv). This is 252 byte comparisons.
- Both x86-64-v3 executables passed the [Mac and Windows compatibility checks](checks/other-hosts.md). Those runs use Linux environments. They provide no native performance numbers.

## Performance

The following tests ran on a Ryzen 9 8945HS. All programs ran at low priority. Three CPUs means the process could use up to three logical CPUs. One means the entire process was pinned to one. Windows and Mac times are excluded. Separate correctness jobs shared the machine. The [raw file results](evidence/cli.tar.gz) and [summaries](evidence/cli-summary.csv) preserve all timed rounds.

### Starting on disk

These tests began with no source or patch pages resident. They used Btrfs on NVMe, three CPUs available and the normal page policy. Each entry is the median of three measured rounds. Times include writing the file, without a forced disk sync.

| Update | R1 | R2 | Lotlab in the R2 run |
|---|---:|---:|---:|
| Go | 2.34 s | 0.62 s | 1.75 s |
| Linux 6 | 21.77 s | 2.43 s | 4.93 s |

The first two columns come from separate series. Disk activity varied. One R2 Linux 6 run took 11.89 seconds and lost its round. The other two took 1.65 and 2.43 seconds. The median does not predict every installation.

### Starting with files in memory

Each entry counts the patches where R2 had the lower median elapsed time. The plain tests compare against Lotlab. The checked tests also include xdelta3 and hpatchz and require beating the fastest of the three. Five rounds measured each smaller input and three measured each release pair. Allowed follows the host's transparent huge page policy. Off forces ordinary pages for each decoder process.

| Workload | Allowed, three CPUs | Allowed, one CPU | Off, three CPUs | Off, one CPU |
|---|---:|---:|---:|---:|
| 20 patches, memory-backed output | 20/20 | 20/20 | 17/20 | 17/20 |
| 20 patches, disk output | 19/20 | 19/20 | 16/20 | 15/20 |
| Eight release updates, memory-backed output | 8/8 | 6/8 | 6/8 | 3/8 |
| 20 checksummed patches, memory-backed output | 20/20 | Not timed | 17/20 | Not timed |

In the short instruction test R2 beat RetroArch C in 194 of 200 rounds and Zaza Zig in 197. On the consecutive-literal test it won every round against each rival. The [short-test records](evidence/short/runs.csv) include output digests. The counts vary with system load, as the [earlier run](../README.md) shows.

### Decoding directly in memory

The [library measurements](../evidence/library-summary.csv) use the same decoder code as R2. Each cell gives the median speed in GB/s across 20 patches, with each patch weighted equally. The test uses buffers already in memory and excludes program startup and file operations. Some libraries allocate their own output, as described in the [test method](../../../benchmarks/library/README.md). A rejection means the decoder declined all 20 checksummed inputs.

| Decoder | Plain | With xdelta3 checksums |
|---|---:|---:|
| Scalar | 20.12 | 14.27 |
| AVX2 | 14.02 | 11.19 |
| AVX-512 | 16.21 | 13.01 |
| xdelta3 | 6.41 | 2.46 |
| Open-VCDIFF | 4.77 | Rejected |
| hpatchz | 6.50 | 2.83 |
| RetroArch | 13.75 | Rejected |
| Zaza | 7.11 | 2.84 |
| Lotlab | 7.87 | 3.06 |
| Oxidelta | 2.70 | 2.51 |

Scalar names the default copy strategy. It still uses AVX2 for checksums. The default had the highest median speed in both columns. Individual patches can favor another implementation.

### Time and memory on the eight releases

These rows use three CPUs, normal page policy and memory-backed output. Wall and CPU times are in milliseconds. CPU time sums work across threads. RSS is peak resident memory in MiB. It includes mapped file pages. The CSV also records samples of anonymous memory separately.

| Update | R2 wall | Lotlab wall | R2 CPU | Lotlab CPU | R2 RSS | Lotlab RSS |
|---|---:|---:|---:|---:|---:|---:|
| curl | 15 | 18 | 15 | 18 | 36.7 | 34.3 |
| FFmpeg | 42 | 61 | 61 | 60 | 98.3 | 83.7 |
| PostgreSQL | 86 | 119 | 166 | 118 | 22.1 | 154.2 |
| TensorFlow | 158 | 220 | 309 | 219 | 23.1 | 258.3 |
| Go | 182 | 300 | 329 | 298 | 34.7 | 494.6 |
| GCC | 528 | 1,429 | 1,075 | 1,421 | 182.5 | 864.4 |
| Linux 5 | 824 | 2,496 | 1,806 | 2,484 | 179.6 | 1,236.9 |
| Linux 6 | 513 | 736 | 890 | 731 | 44.9 | 1,483.1 |

The memory target was below 250 MiB on Go, GCC and Linux 5. All three passed. On the smaller curl test with large pages disabled, the single-CPU median was 2,414 minor faults, below the target of 2,500. Lotlab still finished faster on curl. Go and Linux 6 both exceeded the 5% CPU budget despite finishing sooner with multiple workers. A lower wall time does not mean less CPU work.

## Limits on the claim

The full [coverage criteria](evidence/cli-coverage.txt) require every comparison program, encoding, machine and storage combination. R2 covers a subset. The Intel runs used R1 and stopped before five large release pairs because of memory pressure. The evidence supports specific wins in the tables above. It cannot establish a universal speed record.

See [how to repeat the tests](reproduce.md). Run `python3 -B reports/v02/recheck.py` to reconstruct the summaries without a compiler or the external datasets.
