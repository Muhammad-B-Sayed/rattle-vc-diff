# Linux 0.2, first candidate

The [0.2.0 release record](release/README.md) covers the shipped programs and refreshed measurements. This page preserves the first candidate's results.

Candidate R1 corresponds to decoder commit `a1e59e5`. The [three program hashes](builds.sha256) identify this build. The 0.1 downloads remain separate.

## What changed

The decoder accepts xdelta3 application metadata and verifies the Adler-32 checksum when a window carries one. A large patch can be read one window at a time. For a new destination, independent windows can be decoded and written once. The checked helpers cover scheduling, byte ranges and checksum arithmetic. The [proof scope](../../PROOF_SCOPE.md) explains which file and thread operations still rely on tests.

## Correctness

- All three [Linux programs](checks/proof-and-cli.txt) matched the 72-case profile. Each passed 11,488 one-bit changes, tests of short files, overlapping copies, aliases, competing errors, pipes and refused thread creation. The suite grew by two checks during the build. The [final rerun](checks/repeated-files.txt) passed all 58 checked-window tests on each hash.
- The extracted archive passed [28,500 checks](checks/package.txt). Each program [streamed 65 GiB](checks/large.txt) and produced exactly the expected bytes. Each encoded field still has a 32-bit limit.
- [16,384 fresh seeds](checks/random.txt) covered all 256 opcodes. Half used metadata and checksums. The independent encoders and reference decoders checked the plain content. Testing exact and one-byte-short capacities on each executable gave 98,304 candidate checks.
- Three previously unused release pairs, SQLite, gzip and curl, supplied [108 additional checks per program](checks/hold-scalar.json). All expected failures, including corrupted later checksums, preserved existing output. The [AVX2](checks/hold-avx2.json) and [AVX-512](checks/hold-avx512.json) runs used the same patch hashes.
- Each executable passed [361 public checks](checks/public-scalar.csv), covering 304 distinct input and expected-answer combinations. Of the 239 originals, 106 decoded unchanged. The others had expected rejections. Conversions are counted separately. The [public data sets](checks/corpora.txt) matched all 225 pinned cases. See [small inputs](checks/matrix-inputs.csv), [five releases](checks/matrix-medium.csv) and [three large releases](checks/matrix-large.csv) for direct byte comparisons. The largest three use the original and checksum-added streams. The smaller cases also have fresh xdelta3 encodings.
- [Deliberate mistakes](checks/mutations.csv) exercised proof failures and a runtime test for ignoring a checksum. A specification change that returned the wrong error failed the fixtures. This checks whether a test detects a specific mistake. It cannot establish that every possible mistake would be detected.

## File benchmarks

Each trial starts a fresh program, reads a source and patch, and writes a new file. The timer stops before the independent output hash check. Warm runs require the source and patch to be resident. The normal mask allows three logical CPUs for every program. Single means one. Large pages allowed follows the machine policy. Off disables them in each measured process. The [raw records](evidence/cli.tar.gz) include the untimed compatibility probes and separate memory samples.

The table counts how often Rattle's median was lower than Lotlab's on the original 20 plain patches. Each median uses five runs. The Intel machine ran Linux under WSL2. Its measurements do not describe the native Windows preview.

| Output and CPU | Large pages allowed | Large pages off |
|---|---:|---:|
| Ryzen 9 8945HS, tmpfs, three CPUs | 20/20 | 16/20 |
| Ryzen 9 8945HS, tmpfs, one CPU | 20/20 | 17/20 |
| Ryzen 9 8945HS, Btrfs, three CPUs | 19/20 | 16/20 |
| Ryzen 9 8945HS, Btrfs, one CPU | 19/20 | 16/20 |
| Core i5-12500H, tmpfs, three CPUs | 15/20 | 17/20 |
| Core i5-12500H, tmpfs, one CPU | 15/20 | 16/20 |

On the Ryzen with three CPUs available and large pages allowed, R1 won all eight plain release updates against Lotlab. With large pages disabled, Lotlab won curl. On one CPU, R1 won six with large pages allowed and four with them off. The two curl tests use different versions. Only three release pairs fit the Intel host's memory budget. R1 won one of those with three CPUs and large pages allowed. The Intel FFmpeg run reached its memory throttle, so interpret its time with care.

The following [warm release results](evidence/cli-summary.csv) use the Ryzen, three CPUs and large pages allowed. Times are medians in milliseconds. RSS is the highest resident memory reported in the timed rounds, in MiB. Memory-mapped file data can count toward RSS. The CSV also contains separate samples of anonymous memory.

| Update | R1 wall | Lotlab wall | R1 CPU | Lotlab CPU | R1 RSS | Lotlab RSS |
|---|---:|---:|---:|---:|---:|---:|
| Go | 155 | 233 | 280 | 231 | 35 | 498 |
| GCC | 478 | 1,129 | 940 | 1,123 | 185 | 866 |
| Linux 5 | 812 | 2,437 | 1,752 | 2,424 | 181 | 1,247 |
| Linux 6 | 479 | 656 | 832 | 652 | 45 | 1,483 |

The Go patch with checksums took 188 ms for R1, 394 ms for Lotlab, 438 ms for hpatchz and 711 ms for xdelta3 in a three-round run. The full data show why elapsed and CPU time both matter. Go and Linux 6 used more CPU than the 5% target despite shorter warm elapsed times.

Cold runs tell a different story. On Btrfs over NVMe the runner evicted only the source and patch and checked that no pages remained resident before each process. Go took 2.34 s for R1 versus 1.68 s for Lotlab. Linux 6 took 21.77 s versus 4.71 s. Each uses three rounds, low I/O priority and no forced output sync. Background disk activity can change these timings.

## In-memory comparison

The [library tests](evidence/library-summary.csv) exclude file reads and writes. They include allocations made inside a decoder. RetroArch, Zaza and Oxidelta allocate a result inside the timed call. Other adapters can reuse caller storage. The tests use three processes per program and three timed decodes per process after a warmup. The C, C++, Rust and Zig builds target x86-64-v3. AVX-512 is listed separately.

For the paired-instruction test, the [in-memory results](evidence/library.tar.gz) give 307 microseconds for scalar, 300 for AVX2, 300 for AVX-512, 534 for RetroArch and 562 for Zaza. Including process startup and file I/O, the [packaged scalar program](evidence/short/runs.csv) beat RetroArch in 160 of 200 rounds and Zaza in 168. This meets the 160 mark against C but misses the target of more than 160. On the consecutive-literal test it won all 200 against each.

## Recheck the results

Run `python3 -B reports/v02/recheck.py` from the repository root. The script verifies the archived records, recomputes both sets of summaries and checks the short tests. See the [file protocol](../../benchmarks/matrix/README.md), [library protocol](../../benchmarks/library/README.md) and [short tests](../../benchmarks/short/README.md) for methods.

The [coverage log](evidence/cli-coverage.txt) records gaps. The 100 refused file probes were Google's unsupported checksum formats. They never count as wins. The 399 measured combinations span selected programs and two hosts. The strict full matrix is incomplete. These results do not support a universal fastest-decoder claim.
