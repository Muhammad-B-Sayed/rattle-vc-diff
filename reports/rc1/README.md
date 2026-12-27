# Rattle VCDIFF 0.1.0-rc.1 measurements

On this Linux PC, Rattle VCDIFF took 190 ms to rebuild the 469 MB Go 1.19.3 archive. Lotlab took 250 ms, xdelta3 took 401 ms and Google Open-VCDIFF took 1,331 ms. Each command received the same original archive and the same 45 MB patch. All four produced the same bytes. Each time is the median of five measured runs.

This measures **applying a patch**. The clock covers starting the program, reading files, decoding and writing the output. It excludes network transfer, creating the patch, waiting for the disk to persist the result, and any other installation work. The [verification report](../../docs/verification.md#release-candidate-1) covers Linux, Mac and Windows.

Recalculate the main comparisons locally with `python3 benchmarks/check-report.py`. The [checker](../../benchmarks/check-report.py) uses only the recorded CSV files and Python's standard library. It skips warm-up rounds and verifies the sample counts, order, medians and paired results. The two wider comparisons report the fastest eligible rival on each row.

## Twenty patches

The [main set](../expanded/inputs.csv) mixes software updates and generated cases. Each program ran 20 times per input across two passes. Each row below gives equal weight to every input. The speed ratio is the geometric mean of the competitor's median time divided by Rattle's median time per patch. A ratio of 3 means the job took one third as long. The [raw rounds](normal-runs.csv) and [summary](normal-times.csv) include a comparison with the [preceding Rattle build](../dense/builds.sha256).

| Compared with | Rattle relative speed | Rattle won on median | Rattle finished first in paired rounds |
|---|---:|---:|---:|
| xdelta3 | 3.02× | 20/20 | 400/400 |
| Google Open-VCDIFF | 5.56× | 20/20 | 400/400 |
| xdelta-rs | 2.83× | 20/20 | 400/400 |
| Lotlab | 1.77× | 20/20 | 400/400 |

With all programs restricted to the same logical CPU, Rattle averaged 1.76× Lotlab's speed on these 20 inputs and won all 400 paired rounds. See [one-CPU rounds](pinned-runs.csv) and [medians](pinned-times.csv). The previous Rattle build finished within 1% overall on the main tests under either CPU setting. The new memory layout targets much larger files.

## Eight software updates

Times are in milliseconds. Each row uses one of the [recorded xdelta3 patches](file-checks.csv) on uncompressed release archives. Each tool ran one excluded warm-up and five measured rounds in shuffled order. The output limit for Rattle and Google was 2 GiB on every case. Neither received the expected output length.

| Update | Rattle | Lotlab | xdelta3 | Open-VCDIFF |
|---|---:|---:|---:|---:|
| curl | 15.49 | 18.39 | 30.88 | 73.21 |
| FFmpeg | 38.89 | 57.97 | 104.32 | 253.87 |
| PostgreSQL | 65.46 | 108.01 | 183.70 | 505.51 |
| Go | 190.26 | 249.74 | 401.38 | 1,331.25 |
| TensorFlow | 110.68 | 188.44 | 294.65 | 891.80 |
| GCC | 436.36 | 1,137.68 | 1,970.25 | 4,845.61 |
| Linux 5 | 805.74 | 2,449.93 | 4,168.09 | 10,684.59 |
| Linux 6 | 444.26 | 678.51 | 883.97 | 3,136.27 |

Rattle won all 40 measured rounds against each program. The geometric mean speed ratios across the eight pairs were 1.73× Lotlab, 2.81× xdelta3 and 7.82× Open-VCDIFF. These results cover the default CPU setting. Parallel work can cost more CPU time and memory. On Go, Rattle used 370 ms of total CPU time across threads and 523 MiB of peak memory. Lotlab used 247 ms and 498 MiB. See [rounds](release-runs.csv) and [time, CPU and memory](release-times.csv).

## Where the result changes

On one CPU, the new [memory reuse strategy](../../docs/optimization.md) brought the first Go update down to 237.06 ms. The previous build took 259.98 ms. Lotlab took 249.86 ms. Rattle won all 11 paired rounds and used 557 MiB, about 59 MiB more than Lotlab. See [one-CPU data](single-runs.csv) and [summary](single-times.csv).

With normal CPU access and large memory pages disabled just for the test processes, Lotlab had the lower median, 244.76 ms against 246.24 ms. Rattle was quicker in four of the five matched rounds. This is too close to call a dependable lead. See [ordinary-page rounds](ordinary-runs.csv) and [summary](ordinary-times.csv). The Mac and Windows checks used Linux compatibility environments. Neither supplied timing numbers for this release.

The [Go 1.19.3 to 1.19.4 update](holdout.sha256) was tested on the preceding build before this release. In the [seven-round repeat](holdout-runs.csv), the release candidate took 201.22 ms, the previous Rattle build took 198.61 ms and Lotlab took 327.58 ms.

## A new update after freezing the code

We picked [Go 1.19.4 to 1.19.5](go195.sha256) only after freezing the three binaries. This pair played no part in choosing algorithms or thresholds. The new tar file contained 469,040,640 bytes. All three builds reproduced it. The scalar program won each of seven timed rounds against all three competitors under both CPU settings.

| Setting | Rattle | Lotlab | xdelta3 | Open-VCDIFF |
|---|---:|---:|---:|---:|
| [Normal scheduling](go195-regular.csv) | 194.07 ms | 252.42 ms | 393.92 ms | 1,315.21 ms |
| [One CPU](go195-single.csv) | 241.80 ms | 259.46 ms | 392.97 ms | 1,340.39 ms |

## Wider field

The first [23 rival commands](broad-programs.csv) include different versions and modes of some projects. Of 460 rival and input combinations, 449 qualified for timing. The vcdiff-decoder adapter failed on 11 inputs. Failed runs received no speed credit. Rattle had the lowest median on all 20 rows against the programs that produced valid output. See the [closest competitor per input](leaders.csv), [all medians](broad-summary.csv) and [raw measurements](broad-runs.csv).

We separately timed [three more programs](other-programs.csv) with Rattle, Lotlab and Oxidelta in memory mode, using [the same adapters as before](../dense/README.md#additional-file-tools). All six passed every comparison. Rattle recorded the lowest median on all 20 inputs in this group and on the [three-round Go comparison](other-go.csv). See [rounds](other-runs.csv) and [medians](other-summary.csv).

The exploratory [single run on Go](go-screen.csv) is separate. Of 24 commands including Rattle, 22 produced correct output. The other two exited unsuccessfully. A single run cannot rank close competitors.

## Conditions

A Ryzen 9 8945HS with 16 logical CPUs ran Linux 7.3.10 with transparent huge pages set to `madvise`. Normal runs used the available cores. CPU-restricted runs used CPU 0. Inputs were warm. Main test files were on tmpfs. Release inputs were on Btrfs and outputs on tmpfs. The timer excluded byte comparisons. We ran commands one at a time at nice 15 and idle I/O priority. When a resource pause interrupted a timing, we dropped the incomplete series or, for the large release test, the entire interrupted round and repeated it in the same order.

These results describe the [tested binaries](builds.sha256), [commands](programs.csv) and [procedure](../../benchmarks/README.md#release-candidate-1). They support a claim of the lowest median on the 20 tested cases among eligible commands on this machine. They cannot establish a worldwide ranking across all patches, computers, or library-only calls.
