# Large independent updates

December 26, 2026. The main test machine was a Geekom with a Ryzen 9 8945HS, 16 logical CPUs, Linux 7.3.10 and transparent huge pages set to `madvise`. Timings measure the whole file command, including program startup, reading, decoding and writing. They exclude making or downloading the patch and waiting for durable storage. Each timed output had to match the target byte for byte.

## What changed

The Go 1.19.2 to 1.19.3 update has 56 independent windows. Its 469 MB source is small enough to keep in memory. Reading each window's entire dictionary separately would read 3.62 GB because their ranges overlap. The previous build also kept the full 469 MB output in memory.

Rattle now checks the instructions while reading the original file. That check keeps lengths and addresses, without allocating an instruction list. Each worker reuses a small buffer and writes finished windows to the right file offsets. The most instruction-heavy windows need more time, so the scheduler counts instructions and bytes when dividing the work. If a patch uses a previous target window as a dictionary, Rattle uses the ordinary decoder.

The [proofs](../../PROOF_SCOPE.md) cover the in-memory decoder and successful validation of a complete independent window. File scheduling and operating system behavior are covered by [tests](../../docs/verification.md#dense-updates). These are [local Linux builds](builds.sha256).

## Main tests

The [20 inputs](../expanded/inputs.csv) mix releases and generated cases. These were available during development. The ratio is the competitor's median elapsed time divided by Rattle's for each case, combined with a geometric mean so each case counts equally. Each program had 20 measured rounds per case across two passes, with one warm-up excluded from each pass. The full commands and executable hashes are in [programs.csv](programs.csv).

| Compared with | Relative speed of Rattle | Time saved | Lower medians | Quicker rounds |
|---|---:|---:|---:|---:|
| xdelta3 | 2.99× | 66.5% | 20/20 | 400/400 |
| Google Open-VCDIFF | 5.55× | 82.0% | 20/20 | 400/400 |
| xdelta-rs | 2.81× | 64.4% | 20/20 | 400/400 |
| Lotlab | 1.76× | 43.1% | 20/20 | 400/400 |
| Lotlab on one CPU | 1.75× | 43.0% | 20/20 | 400/400 |

The main suite did not exercise the new large-file path. Compared with the [previous build](../updates/README.md) in the same run, these 20 cases changed by less than 0.2% overall. See the [normal results](normal-times.csv), [normal rounds](normal-runs.csv), [one-CPU results](pinned-times.csv) and [one-CPU rounds](pinned-runs.csv).

## Separate Go tests

After choosing the executable, we tested the next Go update, 1.19.3 to 1.19.4, without further tuning. We used the official [Go download archive](https://go.dev/dl/), checked the compressed file's SHA-256 and used the uncompressed tar streams in the same xdelta3 command. The new build won all seven measured rounds. Rattle took 195.12 ms, Lotlab took 319.05 ms and the previous Rattle took 285.37 ms. That saves 38.8% of Lotlab's time on this pair. See the [input hashes](holdout.sha256) and [individual rounds](holdout-runs.csv).

The original Go case gives a more specific limit. With a single CPU, Lotlab won all 11 measured rounds at 244.24 ms against 250.97 ms. With normal CPU access and large memory pages disabled for just the test processes, Rattle took 233.62 ms against 244.09 ms and won all five rounds. Parallel execution uses more total CPU time and can be sensitive to scheduling. See the [single-CPU measurements](single-runs.csv), [summary](single-times.csv), [ordinary-page measurements](ordinary-runs.csv) and [summary](ordinary-times.csv).

## Wider comparison

We also ran the same 20 inputs with [23 competing configurations](broad-programs.csv). Some are different modes or versions of one project. Rattle had the lowest median on every row in this pass. Of 460 possible rival and input combinations, 449 passed the initial output check. The vcdiff-decoder adapter failed 11 cases. Failed entries received no timings. Each successful combination has five measured runs. See the [fastest competitor per case](leaders.csv), [all results](broad-summary.csv) and [rounds](broad-runs.csv).

A [one-run screen on Go](go-screen.csv) used the same field with the common output limit where supported. Rattle took 188 ms, Lotlab 242 ms and HDiffPatch's memory mode 301 ms. Two commands exited unsuccessfully. A single run helps select which programs to investigate but cannot establish a reliable speed ranking. The separate release comparison uses repeated runs.

## Eight real updates

Each number is the median time in milliseconds to apply a patch to an uncompressed archive. Lower is better. We used the same [eight xdelta3 patches](../public/corpora.csv) for each program and wrote to a memory-backed filesystem. Each program ran once to warm up, then five times in randomized order. We discarded interrupted runs when the resource monitor paused a test.

| Update | Rattle | Lotlab | xdelta3 | Open-VCDIFF |
|---|---:|---:|---:|---:|
| curl | 14.65 | 17.23 | 29.51 | 70.19 |
| FFmpeg | 36.38 | 56.19 | 98.09 | 245.21 |
| PostgreSQL | 65.38 | 103.75 | 176.44 | 495.94 |
| Go | 188.16 | 250.81 | 405.54 | 1,331.16 |
| TensorFlow | 108.09 | 171.79 | 283.23 | 863.18 |
| GCC | 425.11 | 1,105.39 | 1,957.46 | 4,795.67 |
| Linux 5 | 835.17 | 2,687.34 | 4,615.71 | 11,295.51 |
| Linux 6 | 451.06 | 566.83 | 806.41 | 3,045.14 |

Rattle finished first in all 40 rounds. With equal weight per update, the speed ratios were 1.68× against Lotlab, 2.80× against xdelta3 and 7.84× against Open-VCDIFF. The earlier [Go result](../updates/README.md) was close to a tie. This version used 25% less elapsed time than Lotlab on Go. It used 388 ms of total CPU time and 523 MiB of peak memory, compared with 249 ms and 498 MiB for Lotlab. See [individual runs](release-runs.csv) and [summary with resource use](release-times.csv).

## Windows host

The Intel Core i5-12500H ran the same scalar and AVX2 Linux programs inside Alpine 3.25.1 on WSL2. The monitor detected memory pressure on this 16 GB host. The [Go timings](windows.csv) varied enough that the seven-round result on an ext4 disk was inconclusive. The medians were 306.72 ms for scalar, 338.01 ms for AVX2 and 304.35 ms for Lotlab. With one CPU, Lotlab won at 291.20 ms against 416.70 ms for scalar and 453.00 ms for AVX2. A separate memory-backed test stopped at six of nine rounds under memory pressure. Its partial medians were 340.40 ms for scalar and 283.67 ms for Lotlab.

These runs used one warm-up followed by fresh processes in randomized order, a monotonic wall clock and a byte comparison outside the timer. We repeated interrupted measurements. Lotlab was compiled for the local CPU. WSL2 tests compatibility with the Linux binaries. There is no native Windows speed claim.

Each binary passed 47 oracle cases, 788 stream checks, 344 generated checks, 7,128 single-bit changes, 62 file checks, 17 dense checks, 15 dense window checks, a 5 GiB streaming test and the real Go update. The local xdelta3 3.3.0 build rejected the conflicting source flags with a different error message than the pinned Linux baseline. Both Rattle programs returned the expected result.

The comparison covers these machines, inputs and commands. It does not establish a universal speed ranking.

## Additional file tools

We tested [ROM Weaver 0.29.2](https://github.com/rom-weaver/rom-weaver/tree/8bd242dc6e56f673c4d9022caf71bd67775b536c), [slap 1.0.0](https://github.com/nyuutsu/slap/releases/tag/v1.0.0) and [XDeltaSharp 3.0.0](https://www.nuget.org/packages/xdelta/3.0.0) alongside Rattle, Lotlab and Oxidelta's memory mode. We used ROM Weaver's own file handler with automatic threading in a small command, slap in raw mode, and the .NET 10 library via three file streams. ROM Weaver shares decoding code with Oxidelta. These are six commands, not six unrelated algorithms.

Rattle had the lowest median on [20 of 20 inputs](other-summary.csv). Each program passed all output comparisons. We used five measured rounds per case in batches of five cases, seeds 30811, 30816, 30821 and 30826. On the [separate Go update](other-go.csv), three measured rounds gave medians of 186 ms for Rattle, 247 ms for Lotlab, 439 ms for ROM Weaver, 549 ms for Oxidelta, 587 ms for XDeltaSharp and 1,715 ms for slap. We used seed 54091, excluded warm-ups and set the Rattle limit to 2 GiB. See the [commands and hashes](other-programs.csv) and [individual rounds](other-runs.csv).
