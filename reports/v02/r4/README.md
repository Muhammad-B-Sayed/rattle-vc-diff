# Linux 0.2, fourth candidate

The [0.2.0 release](../release/README.md) ships these exact three executables. The archive changed to include the final instructions and version number. This page preserves the original R4 runs.

R4 keeps the new checksums and file handling. It sends small, instruction-heavy updates through the in-memory decoder. It can also write a long repeated section directly when the remaining edits only need source bytes or patch data. These choices came from the [third candidate](../r3/README.md) results. This is a local development build.

With three CPUs available on AMD, the geometric mean speed across the eight software updates was 1.15× V1 with the normal page policy and 1.52× V1 with large pages disabled. R4 won six of eight against V1 under normal settings. Curl and FFmpeg took slightly longer. Across the full 28 patches, R4 beat Lotlab on all 28 under both policies with memory-backed output.

The result changes on other hardware. Under normal settings on the Intel host, the three-CPU run was essentially tied with V1 overall. The 20 smaller patches were the only ones timed there.

## Verified output

- The [three executables](builds.sha256) passed the [proof and file tests](checks/proof-and-cli.txt). Each decoded 65 GiB byte for byte, preserved the previous file on a short limit and passed [45 targeted block and pipeline tests](checks/files.txt). The last four tests were added during verification and rerun on each saved binary.
- [16,384 new random seeds](checks/random.txt) covered every instruction code. Three executables at two output limits gave 98,304 checks. The extracted package passed [28,500 more](checks/package.txt). The [mutation run](checks/mutations.txt) caught 17 deliberate mistakes, including a lost suffix after a long repeat.
- Each executable matched 28 files in three encodings, for 252 byte comparisons. [Main suite](checks/matrix-main.csv) and [kernel releases](checks/matrix-kernel.csv) include the original patches, the same instructions with checksums and fresh xdelta3 encodings.
- Each executable also passed 361 public fixture rows and 108 checks on the SQLite, gzip and curl pairs held out for R1. The public rows include expected refusals and conversions. See [scalar](checks/public-scalar.csv), [AVX2](checks/public-avx2.csv), [AVX-512](checks/public-avx512.csv) and the [release-pair report](checks/hold-scalar.json).

Rattle checks the in-memory decoder and the arithmetic of splitting copies between disk and memory. File ordering, readback, threads and system calls have separate tests. The [proof scope](../../../PROOF_SCOPE.md) explains the limits.

## Same-machine comparisons

V1 is the published 0.1.0 scalar program. R2 is the [second development build](../r2/README.md). The Lotlab binary targets the same x86-64-v3 instruction set. All four programs received identical inputs, the same CPU allowance and the same memory page policy. The larger release pairs used a 2 GiB output limit on all three Rattle builds.

Each program ran once to check compatibility and then four times against each patch. The first position rotated each round. Every output had to match the target size and SHA-256. Each speed ratio divides the baseline median time by R4's median for each patch and takes the geometric mean across patches. Above 1× favors R4. Wins count strictly lower medians. Small differences can reverse with scheduling and disk activity.

AMD used a Ryzen 9 8945HS on Linux. Its memory-backed rows cover 20 small patches and eight software updates. The disk rows cover the 20 smaller patches on Btrfs. All inputs started in memory. The allowed policy lets Linux use transparent huge pages. Off forces ordinary pages for every tested program. Intel covers only the 20 smaller patches on a Core i5-12500H running Linux via WSL2. See the [host checks](checks/other-hosts.md). The CPU labels describe how many logical CPUs the program could use. The decoder can choose fewer workers.

| Test | vs V1 | Wins | vs R2 | Wins | vs Lotlab | Wins |
|---|---:|---:|---:|---:|---:|---:|
| AMD, three CPUs, pages allowed | 1.047× | 16/28 | 1.017× | 19/28 | 1.851× | 28/28 |
| AMD, one CPU, pages allowed | 1.011× | 15/28 | 1.016× | 12/28 | 1.663× | 27/28 |
| AMD, three CPUs, pages off | 1.202× | 23/28 | 1.085× | 21/28 | 1.589× | 28/28 |
| AMD, one CPU, pages off | 1.219× | 21/28 | 1.041× | 14/28 | 1.390× | 21/28 |
| Intel, three CPUs, pages allowed | 0.998× | 8/20 | 1.017× | 9/20 | 1.546× | 16/20 |
| Intel, one CPU, pages allowed | 1.040× | 13/20 | 1.032× | 13/20 | 1.599× | 16/20 |
| Intel, three CPUs, pages off | 1.153× | 15/20 | 1.105× | 16/20 | 1.639× | 19/20 |
| Intel, one CPU, pages off | 1.207× | 13/20 | 1.085× | 11/20 | 1.607× | 18/20 |
| AMD, disk, three CPUs, pages allowed | 0.974× | 6/20 | 1.013× | 10/20 | 2.042× | 19/20 |
| AMD, disk, one CPU, pages allowed | 1.007× | 9/20 | 0.989× | 8/20 | 2.106× | 19/20 |
| AMD, disk, three CPUs, pages off | 1.090× | 12/20 | 1.079× | 12/20 | 1.567× | 18/20 |
| AMD, disk, one CPU, pages off | 1.224× | 15/20 | 1.072× | 14/20 | 1.613× | 17/20 |

The [scores](scores.csv) also separate the small tests and releases. Each [run directory](evidence/) contains hashes, raw measurements, CPU settings and per-patch results.

### Where Lotlab matched or beat R4 with memory-backed output

The two curl entries refer to different versions. The `inputs` prefix names the smaller suite and `pairs` names the eight software updates.

| Test | Patches |
|---|---|
| AMD, one CPU, pages allowed | `pairs/linux6` |
| AMD, one CPU, pages off | `inputs/curl`, `pairs/curl`, `pairs/ffmpeg`, `pairs/go`, `pairs/linux6`, `pairs/postgresql`, `pairs/tensorflow` |
| Intel, three CPUs, pages allowed | `inputs/curl`, `inputs/scatter`, `inputs/sqlite`, `inputs/sqlite-zip` |
| Intel, one CPU, pages allowed | `inputs/curl`, `inputs/scatter-back`, `inputs/sqlite`, `inputs/sqlite-zip` |
| Intel, three CPUs, pages off | `inputs/sqlite-zip` |
| Intel, one CPU, pages off | `inputs/curl`, `inputs/literal` |

### Eight software updates on AMD

Three CPUs were available with normal memory settings and memory-backed output. All times are milliseconds. Wall time measures the wait for completion. CPU time adds the work across threads. Peak resident memory includes mapped files and is shown in MiB.

| Update | V1 wall | R2 wall | R4 wall | Lotlab wall | R4 CPU | Lotlab CPU | R4 peak |
|---|---:|---:|---:|---:|---:|---:|---:|
| curl | 13.5 | 14.2 | 14.2 | 17.4 | 14.0 | 17.2 | 36.7 |
| FFmpeg | 35.3 | 37.6 | 36.2 | 53.2 | 73.1 | 52.7 | 106.3 |
| PostgreSQL | 62.9 | 66.9 | 60.8 | 101.3 | 149.7 | 100.6 | 31.6 |
| TensorFlow | 106.2 | 116.3 | 95.5 | 163.6 | 268.4 | 162.5 | 31.8 |
| Go | 187.5 | 164.5 | 162.2 | 239.2 | 297.2 | 237.6 | 34.7 |
| GCC | 643.7 | 451.7 | 451.0 | 1,093.0 | 946.5 | 1,087.5 | 182.5 |
| Linux 5 | 1,332.1 | 792.3 | 787.7 | 2,358.6 | 1,749.6 | 2,347.9 | 179.6 |
| Linux 6 | 431.9 | 433.2 | 420.1 | 516.6 | 587.2 | 512.8 | 45.3 |

The memory goal was below 250 MiB on Go, GCC and Linux 5. All three passed. On the smaller curl test with one CPU and large pages off, minor faults fell from 11,924 on V1 to 694 on R4. Lotlab still finished that test about 3% sooner. Go and Linux 6 exceeded the target of staying within 5% of Lotlab's CPU time even though the elapsed times were lower.

### Separate checksum and disk checks

On checksummed patches, R4 beat the best median of Lotlab, xdelta3 and hpatchz on 19/20 with large pages allowed and 17/20 with them disabled. These used five measured rounds with three CPUs and memory-backed output. V1 cannot process the xdelta3 checksum extension.

On NVMe the source and patch started outside the operating system's page cache. Go took 0.52 s for R4 and 1.54 s for Lotlab. Linux 6 took 2.62 s for R4 and 4.65 s for Lotlab. These are three-round medians with three CPUs available. File writes were included, with no forced disk sync.

[Raw checksum and cold runs](evidence/cli.tar.gz) · [Summary](evidence/cli-summary.csv) · [Unmeasured combinations](evidence/cli-coverage.txt)

Run `python3 -B reports/v02/recheck.py` to verify the records offline. See [how to repeat the tests](reproduce.md). These results measure decoding and writing a file. They cannot establish the speed of a whole installer or a universal speed record.
