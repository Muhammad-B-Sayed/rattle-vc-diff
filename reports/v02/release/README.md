# Linux 0.2.0 release measurements

The three programs in the [release archive](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/tag/v0.2.0) match the [R4 executables](../r4/builds.sha256) from commit `2359872` byte for byte. The archive has a new name, updated instructions and its own [SHA-256](package.sha256). The file tests below ran the default executable extracted from that archive. The in-memory tests use separate programs that call the same decoder functions.

## Which binary to use

Start with **`rattle-vcdiff`**. The default already uses AVX2 to calculate Adler-32. The word `scalar` describes how it copies earlier output. It can double the amount copied on each step of a long repeat. The two alternatives finish the expansion in fixed blocks of 32 or 64 bytes.

On this Ryzen 9 8945HS the default had the highest median throughput across 20 patches with and without checksums. These are GB/s, measured inside each program. Larger numbers mean faster decoding.

| Program | Plain | With checksums | Repeated pattern, plain | New bytes only, plain |
| --- | ---: | ---: | ---: | ---: |
| rattle-vcdiff | 20.16 | 15.10 | 63.55 | 35.88 |
| rattle-vcdiff-avx2 | 14.11 | 11.00 | 7.41 | 36.35 |
| rattle-vcdiff-avx512 | 15.98 | 13.13 | 14.14 | 34.42 |

The last two columns isolate different operations. The `overlap` case expands seven bytes into 8 MiB. In [expand](../../../bulk/src/lib.rt), each full block goes through a [separate copy routine](../../../wide/src/lib.rt). Disassembly of the release programs confirms a load, store, `vzeroupper` and return on each such call. The default [extend](../../../bulk/src/lib.rt) grows its blocks and needs far fewer calls. For `literal`, the patch contains all 8 MiB of new data and the repeated-copy loop never runs. This explains why the choice matters on some files. The tests do not isolate the cost of any one instruction.

The [fresh library results](library/summary.csv) cover all three Rattle entry points and seven other implementations. The [adapter hashes](library/manifest.json) identify the proved benchmark programs and their verdicts. A single logical CPU ran five rounds of three timed calls per patch and program, after one warmup call per process. Every successful call had to return the exact file. The timer excludes startup and file access. Rejected checksummed inputs have blank times. The [earlier results](../evidence/library-summary.csv) belong to R1.

## The demo

The [video measurements](demo/twenty-runs.csv) and the [release rerun](replay/twenty-runs.csv) used identical executable bytes, inputs and command arguments. Both use warm files on a Ryzen 9 8945HS running Linux 7.3.10-6-omarchy. All 16 logical CPUs were available, with normal page settings and memory-backed output. The program starts, reads, decodes and writes a new file before the timer stops. Output comparisons follow the timer. The video names four rivals. Its footnote counts the [full 0.2.0 survey](#all-31-rival-configurations).

Each series ran the [20 patches](../../expanded/inputs.csv) forward and backward. Each pass excluded a warmup and shuffled the programs in each of ten timed rounds. For each patch, divide the other program's median by the Rattle median. The table gives the geometric mean of those 20 ratios. A value above 1 favors 0.2.0.

| Comparison | [Demo](demo/twenty-medians.csv) | [Release rerun](replay/twenty-medians.csv) | Lower Rattle median in each series |
| --- | ---: | ---: | ---: |
| xdelta3 | 2.98× | 2.94× | 20/20 |
| Google Open-VCDIFF | 5.47× | 5.41× | 20/20 |
| xdelta-rs | 2.79× | 2.78× | 20/20 |
| Lotlab rxdelta | 1.75× | 1.74× | 20/20 |
| Rattle 0.1.0 | 0.998× | 0.997× | 7/20 |

The two Rattle releases were effectively tied on these smaller patches. The video's Rust comparisons express time saved as one minus the reciprocal of the unrounded speed ratio. The [commands](demo/commands.csv) use the original Lotlab binary. The other file tests below use the x86-64-v3 build that also runs on Intel.

The Go example rebuilt the same 468,835,840 bytes from a 45,108,410-byte patch. Each program ran once to warm up, then five times in shuffled order. The times below are medians in milliseconds.

| Run | Rattle 0.2.0 | Lotlab | xdelta3 | Google Open-VCDIFF |
| --- | ---: | ---: | ---: | ---: |
| [Demo](demo/go.csv) | 182.1 | 274.7 | 416.8 | 1,311.2 |
| [From archive](replay/go.csv) | 189.7 | 272.7 | 400.6 | 1,268.6 |

The separate [eight-update comparison](../r4/README.md#eight-software-updates-on-amd) used **three logical CPUs** and the same R4 program bytes. With normal memory settings, 0.2.0 finished sooner on six updates and averaged 1.15× the speed of 0.1.0. The separate Go time of 162 ms belongs to that three-CPU run.

## All 31 rival configurations

The packaged Linux command had the lowest median time on every one of the [20 original patches](field/inputs.csv). The [closest result for each patch](field/closest.csv) compares times within the same run. Across 31 distinct rival configurations, 30 handled all 20 patches. The vcdiff-decoder adapter handled nine. That gives 609 valid rival and patch combinations. Each produced the expected bytes. A failed probe received no timing and no credit for either side.

The [commands and executable hashes](field/commands.csv) count different versions or modes of the same program separately. Lotlab and Oxidelta appear in more than one group. Duplicate controls count once. The multigalaxy adapter exited unsuccessfully on all 20 patches and is excluded from the 31.

| Comparison group | Additional configurations | Rounds per patch | Times | Raw data |
| --- | ---: | ---: | --- | --- |
| Original field | 23 | 5 | [Medians](field/broad-summary.csv) | [Runs](field/broad-runs.csv) |
| ROM Weaver, slap and XDeltaSharp | 3 | 5 | [Medians](field/other-summary.csv) | [Runs](field/other-runs.csv) |
| gow-pc-port, ladxhd-vita and Lantern | 3 | 20 | [Medians](field/rust-summary.csv) | [Runs](field/rust-runs.csv) |
| RetroArch C and Zaza Zig | 2 | 20 | [Medians](field/wide-summary.csv) | [Runs](field/wide-runs.csv) |

The closest result was on `pairs`, a generated patch full of short inserts and copies. Rattle took 1.361 ms and RetroArch took 1.604 ms. In a [separate repeat](field/repeat-summary.csv) over [200 rounds](field/repeat-runs.csv), Rattle took 1.353 ms, RetroArch 1.596 ms and Zaza 1.627 ms. Rattle finished sooner in 172 rounds against RetroArch and 181 against Zaza. This repeat allowed all 16 logical CPUs. The pinned single-CPU test below measures a different setup.

All groups used the [file runner](../../../benchmarks/race.py) on the same Ryzen Linux host as the demo. Every decoder got the same warm files on tmpfs, Linux's normal page policy and access to all 16 logical CPUs. The commands ran one at a time at nice 15 with idle I/O priority. Each case started with a compatibility check, then an excluded warmup. Each round shuffled program order. The runner checked exact output bytes after stopping the clock. The CSVs retain failure exit codes without local paths or process IDs.

The first 23 commands matched the [original binary hashes](../../rc1/broad-programs.csv). The [additional file tools](../../dense/README.md#additional-file-tools) used ROM Weaver 0.29.2 with automatic threading, slap 1.0.0 in raw mode and XDeltaSharp 3.0.0 through .NET 10.0.14. The [five embedded decoders](../../field/README.md#fresh-measurements) used the same source revisions as the previous survey. Their [source digests](field/sources.sha256) and the new program hashes distinguish rebuilt adapters from earlier builds. No competitor binaries ship in the archive.

The first two groups ran in batches of five patches in inventory order. Seeds start at 49101 and 30811 respectively, adding five for each new batch. The Rust and C/Zig groups use one pass each with seeds 271226 and 273281. The 200-round repeat uses seed 274774. The checker reconstructs each shuffle, excludes warmups and recomputes the closest rival within each group. When a rival runs in multiple groups, the closest comparison uses the smallest speed ratio for Rattle.

## Short instructions

The [one-CPU file test](short/runs.csv) rotated the order of all three programs and verified every output hash. Each entry counts the rounds in which 0.2.0 finished sooner. These are new runs of the [same workloads](../../../benchmarks/short/README.md) tested on R2.

| Patch | Against RetroArch C | Against Zaza Zig |
| --- | ---: | ---: |
| Short ADD and COPY pairs | 190/200 | 196/200 |
| Consecutive short ADDs | 200/200 | 200/200 |

## Where the lead changed

The [original checksummed run](../r4/evidence/cli-summary.csv) used five rounds. Rattle beat the fastest of Lotlab, hpatchz and xdelta3 on 19 of 20 patches with large pages allowed and 17 of 20 with them disabled. The [20-round follow-up](checked/summary.csv) repeated just the three cases where a rival won. All four programs could use three logical CPUs. The table gives Rattle and Lotlab medians in milliseconds. Lotlab was the fastest rival on each of these cases.

| Patch | Allowed, Rattle | Allowed, Lotlab | Disabled, Rattle | Disabled, Lotlab |
| --- | ---: | ---: | ---: | ---: |
| small | 1.44 | 1.51 | 1.45 | 1.50 |
| literal | 6.84 | 7.91 | 9.35 | 7.99 |
| sqlite-zip | 2.20 | 3.47 | 3.76 | 3.47 |

The small difference on `small` reversed. Two losses persisted with large pages off. In that setting Rattle incurred about 4,142 minor page faults on `literal` versus 2,223 for Lotlab, and 1,466 versus 825 on `sqlite-zip`. A minor fault here can mean Linux had to make a memory page available on first use.

Only `sqlite-zip` meets the file size conditions for the smaller buffer path. The [file driver](../../../cli/src/dense.rt) disables that path for checksummed windows. The `literal` case has no source file bytes and `small` uses a 1 MiB source and less than 1 MiB of output. Both bypass that path even before the checksum check. Most bytes in the two losing patches are new data. Reading the patch and filling a full output buffer touches many pages. Disabling readback alone cannot explain all three original results.

The [20-round release update retest](releases/summary.csv) used normal page settings, warm inputs, three CPUs and memory-backed output. Curl took 15.77 ms against 15.51 ms for 0.1.0. FFmpeg took 41.77 against 40.81 ms. Both beat Lotlab in all 20 rounds. The 128 KiB memory probe requires a source no larger than 32 MiB and one writer. FFmpeg has a 76,124,160-byte source and uses multiple writers. Curl qualifies, but the earlier R2 build without the probe took 15.73 ms on the same run. The measurements do not establish a cause for the small differences.

The 0.974× disk result covered the 20 smaller patches on Btrfs. It did not include the eight release updates. A [12-round rerun](disk/summary.csv) measured 0.976× against 0.1.0 with seven lower medians, and 2.055× against Lotlab with 19 lower medians. Both disk comparisons include writes without a forced sync.

The [Intel WSL2 results](../r4/checks/other-hosts.md) cover the 20 smaller patches on the Linux executable. Available host memory ruled out the eight large updates. The native macOS and Windows programs remain separate 0.1 previews.

## Release checks

The [proof and file checks](verification.txt) rebuilt all three programs and compared them to their Rattle verdicts. The [extracted program digests](programs.sha256) match [R4](../r4/builds.sha256). Two packaging runs produced the same archive digest. The extracted package passed [28,500 checks](package.txt) and all three programs passed [12 read-ahead and fallback checks each](read-ahead.txt). The [R4 report](../r4/README.md#verified-output) records the larger randomized, mutation, file size and public fixture suites on these executable hashes.

Run `python3 -B reports/v02/recheck.py` from the repository root to check the saved evidence offline. The [archive digest](package.sha256) and [media digests](media.sha256) cover the published downloads. The [record checksums](SHA256SUMS) cover the logs and measurements in this directory.

## Repeat the runs

Use the [R4 build and input instructions](../r4/reproduce.md) at tag `v0.2.0`. The [library guide](../../../benchmarks/library/README.md) builds the in-process adapters. For this run, pass `--avx512 --zig /path/to/zig` to the builder with Zig 0.16.0. Build the [short-test programs](../../../benchmarks/short/README.md) separately. The original comparison directory, `$kit`, contains the archived rival commands used in the demo. The matrix comparison directory contains the x86-64-v3 Lotlab build. Each tool checks the relevant inputs or commands against pinned digests.

The following commands use Bash from the repository root, an empty results directory, and the same CPU numbers as the AMD run. Set `kit` to the original comparison directory. The file runs need the published 0.1.0 scalar executable at `build/verified/scalar`. The [progress runner](../../../benchmarks/progress/README.md) also needs the earlier R2 executable. The demo replay starts with the host's normal CPU affinity.

```bash
set -euo pipefail
base=build/v02
archive=rattle-vc-diff-0.2.0-linux-x86_64
tar -xzf "$base/release/$archive.tar.gz" -C "$base/release"
bin="$base/release/$archive/bin"
sha=$(awk '$2 == "scalar" {print $1}' reports/v02/r4/builds.sha256)
results=$(mktemp -d)
mapfile -t small < <(tail -n +2 reports/expanded/inputs.csv | cut -d, -f1 | sed 's@^@inputs/@')
one=(nice -n 15 ionice -c 3 taskset -c 6 python3 -B)
three=(nice -n 15 ionice -c 3 taskset -c 6-8 python3 -B)
"${one[@]}" benchmarks/short/run.py --rattle "$bin/rattle-vcdiff" --cpu 6 \
  --zaza "$base/short/zaza" --retroarch "$base/short/retroarch" \
  --timer "$base/time-one" --output "$results/short"
"${one[@]}" benchmarks/library/run.py --bin "$base/library-bin" --avx512 --zaza \
  --rounds 5 --iterations 3 --formats plain checked --cases "${small[@]}" --output "$results/library"
"${three[@]}" benchmarks/matrix/run.py --comparison "$base/compare" --helper "$base/time-one" \
  --candidate "$bin/rattle-vcdiff" --sha256 "$sha" --build "Linux 0.2.0 scalar x86-64-v3" \
  --formats checked --affinity normal --storage tmpfs --programs rattle lotlab-rust xdelta3 hpatchz \
  --rounds 20 --cases inputs/small inputs/literal inputs/sqlite-zip --output "$results/checked"
python3 -B benchmarks/check-report.py --v02 "$results/checked" --csv "$results/checked/summary.csv"
paired=("${three[@]}" benchmarks/progress/run.py --candidate "$bin/rattle-vcdiff" \
        --sha256 "$sha" --cpus 6-8 --single 6 --affinity normal --pages allowed)
"${paired[@]}" --cases pairs/curl pairs/ffmpeg --rounds 20 --output "$results/releases"
"${paired[@]}" --cases "${small[@]}" --rounds 12 --disk-dir "$base" --output "$results/disk"
TMPDIR=/dev/shm nice -n 15 ionice -c 3 python3 -B benchmarks/demo.py --candidate "$bin/rattle-vcdiff" \
  --comparison "$kit" --output "$results/replay"
nice -n 15 ionice -c 3 python3 -B scripts/check-release.py "$bin" --profile v02 --avx512
```
