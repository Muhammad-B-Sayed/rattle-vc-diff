# Verification notes

## Linux 0.2.0

The [release checks](../reports/v02/release/README.md#release-checks) cover the published archive. The [full verification script](../scripts/verify.sh) uses one Bazel job and saves the three checked binaries in `build/v02/verified/`. The [R4 results](../reports/v02/r4/README.md) apply to the same executable bytes. The sections below record earlier builds.

## Linux 0.1.0

The December 26 run used the compiler and reference revisions in [UPSTREAM.lock](../UPSTREAM.lock). Rattle's fourth and fifth bootstrap stages produced identical compiler bytes. The installed compiler's SHA-256 was `f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`. The reference programs reported xdelta3 3.3.0 and Google vcdiff 0.8.4.

## Reproduce the checks

Run [verify.sh](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/blob/v0.1.0/scripts/verify.sh) from the v0.1.0 checkout. Add `--avx512` on a machine that supports the extended processor profile. It uses two Bazel jobs, builds with proofs enabled and compares each CLI with the executable Rattle produced for its verdict. It saves the checked programs in `build/verified/` so switching Bazel configurations does not replace them.

| Check | Result |
|---|---|
| Python runner tests | 9 passed |
| Mathematical and compiled base-128 readers | 1,109 cases passed for each, including the offsets in the bundled patches |
| Direct AnTT comparisons | 47 fixture results, 9 bounded results and 256 code table entries passed |
| Proved Bazel tests | Instructions, addresses, block copies and decoder passed. Block copies and decoder also passed in the AVX-512 configuration. |
| Live patches | The executable reference and each of the three CLIs passed all 47 cases. Both external programs matched their recorded answers. No crashes or timeouts. |
| Additional CLI checks | 601 passed per variant, covering 9 output limits, 56 target copies, 3 new xdelta3 encodings, one patch containing all 256 codes and 532 distinct shortened inputs |

The generated 256-window patch primes the address caches with distinct source offsets. The generator computes the expected bytes as it writes the instructions. Python, xdelta3, Google vcdiff and the candidate must all agree. The shortened-input checks use the strict Python decoder as the reference. Some prefixes are complete files in their own right.

The CLI builds select whole-program optimization at O3 with fallback disabled. On this revision, `objdump -d -M intel` shows the AVX2 path passing 32 to the instruction loop and calling `wide::copy32` with a YMM load and store. The AVX-512 path passes 64 and calls `wide::copy64` with a ZMM load and store. The entry points share code, so finding vector instructions somewhere in a binary is insufficient.

## Deliberate mistakes

Tests used temporary packages under the ignored `build/` directory. Each phase included an implementation change that broke a proof and a changed mathematical answer that failed independent checks. The original sources stayed intact. Examples include treating an exact fit as too small, incrementing the copy distance instead of doubling it, and clearing the high lanes of the vector before storing it.

For a direct specification check, make a copy of [Window.antt](../format/specs/Window.antt) and change `leb (written + count) limit` to `ltb (written + count) limit`. Run the following in a fresh directory under `build/`. The generated proof must fail on exact fits.

```bash
python3 scripts/check-format-spec.py --spec build/wrong.antt --generate-only build/wrong_cases
bazel build --jobs=2 //build/wrong_cases:format_cases
```

A second experiment changed both the reference code and its mathematical rule to return `SizeMismatch` on a cross-segment copy. The changed reference passed its own proof. Running [the oracle](../oracle/run_diff.py) with that binary as `--candidate` caught exactly the three wrong results, `cross_by_one`, `cross_segment_copy` and `prior_target_cross`. Neither reference tool changed its answer.

## Comparing file tools

The [comparison script](../benchmarks/README.md) ran with `--sized --kib 1024 --warm 5` on a Ryzen 9 8945HS running Linux 7.3.10-6-omarchy. All five programs produced the expected bytes for the long overlapping copy and edited dictionary. The driver made zero substitutions. These were background runs with file I/O and other activity on the host. They check correctness under larger workloads. Use an idle machine for a release timing comparison.

## File planner and performance changes

The earlier three builds passed the checks above plus 428 [file checks](../scripts/check-stream.py) each. These cover exact and short limits, source aliases through hard and symbolic links, piped input and output, cross-mount range copies, sparse history, mixed instructions, both plan budgets and repeated patterns around write boundaries. The generated answers come from the inputs as the script constructs the patch. The memory decoder also runs when patches refer to earlier windows or the plan would be too large.

In temporary packages, replacing a planned source address with zero broke the exact-output proof. Incrementing the copy step instead of doubling it broke the loop proof. Subtracting two instead of one when reading an ADD length broke the literal-run proof. A copy of the mathematical window rule that dropped literal data failed the direct comparisons. Changing the reference and the rule together to mislabel crossing copies again caused exactly three independent oracle failures. The protected files matched the pre-optimization checkpoint.

The [timings and reproduction notes](../reports/performance.md) concern the file application. The regular file path is shared by all three programs. Timing it does not isolate the in-memory vector routines.

## Expanded verification

The December 26 evening run used the same pinned compiler and proved all three builds. On this 16-thread host each passed 8,945 checks across the following groups. Counts describe executions, so the same patch at different limits can appear more than once.

| Group | Per build | What it checks |
|---|---:|---|
| Live oracle | 47 | Pinned patch fixtures and both outside reference programs |
| [Decoder](../scripts/check-decoder.py) | 601 | All opcodes, capacity order, overlap, truncated patches and new xdelta3 encodings |
| [Streaming](../scripts/check-stream.py) | 788 | Files, aliases, pipes, plan budgets and 180 new seeded sparse histories with exact and short limits |
| [Generated](../scripts/check-generated.py) | 344 | 47 valid and 68 invalid patches with independent hand-built answers and a second check by the strict Python decoder |
| [File boundaries](../scripts/check-files.py) | 37 | Large source and patch aliases, fixed affinity, refused workers, 2 MiB and 32 MiB thresholds, 64 MiB default, explicit growth past the default, missing inputs, full devices and invalid arguments |
| [Single-bit changes](../scripts/check-bits.py) | 7,128 | Every bit in all 891 bytes of the 47 pinned patches, one change at a time. The independent decoder accepted 709 and rejected 6,419. The CLI had to match every byte or the exact error and untouched destination. |

Separately the nine runner unit tests, both 1,109-case integer checks, direct AnTT comparisons and uncached Bazel tests passed. The archived executables matched the Rattle proof verdicts byte for byte. All variants use the same file code. The aggregate 26,835 CLI checks therefore do not represent 26,835 independent patches.

Deliberately allocating half the requested length in `prepare` broke the loop proof. Omitting the second read's offset or failing to retain a copy's seed could still pass the build. The new file tests rejected both incorrect executables. Dropping literal data from a temporary window rule broke 29 direct fixture proofs. A matched change to the reference and the specification that mislabeled a crossing copy failed three independent oracle cases again. The actual specification, reference, oracle, corpus and upstream lock stayed unchanged.

The helper proof guarantees termination and buffer length. OS scheduling, file offsets, the packing pass and the actual file writes still depend on the [file assumptions](../PROOF_SCOPE.md) and tests. The checks do not establish zero defects, cover all byte combinations or support every VCDIFF extension.

## Large files and independent updates

Before the independent-window optimization, the [verification script](../scripts/verify.sh) passed on scalar, AVX2 and AVX-512. Each build ran 47 live fixtures, 601 decoder checks, 788 streaming checks, 344 generated checks, 53 file checks, 17 dense update checks and 7,128 single-bit changes. That is 8,978 checks per executable. Counts include repeated inputs under different limits and CPU settings. The nine runner unit tests, both 1,109-case integer checks, AnTT cases and uncached Bazel tests also passed. The executable bytes matched their build verdicts.

In temporary copies, shortening the prepared output and the optional large buffer broke their separate length proofs. Replacing the planner's fallback with a size error broke the window proof. Altering the reference's data slice failed the AnTT fixture build. Changing the reference's crossing error caused three live oracle mismatches. The file tests detected both an omitted read offset and missing sparse history. The first run missed the second mistake because the new dispatch selected ordinary decoding. Two copy counts now check both paths.

The [extra public checks](../reports/public/README.md) run separately. The downloaded data stays out of the default build. The [randomized checker](../scripts/check-random.py) constructed 16,384 valid patches from a fresh seed after the first tuning pass. We replayed those seeds on the final build. It computes each answer directly while selecting operations. Pinned xdelta3 checked 10,163 of the results and Google open-vcdiff checked 6,221 containing earlier-window references. Across 57,279 windows the generator chose every code in the default table. Each executable got an exact limit and a one-byte-short limit, for 98,304 checks. The latter had to preserve the previous output. These small random cases complement the large file paths. They do not sample all possible inputs.

The [large test](../scripts/check-large.py) used a sparse source, copies crossing 4 GiB and changing repeated patterns. Each executable produced 10 GiB and 65 GiB under a 1 GiB process address-space limit. Every byte went through a pipe to a separate checker. Both sizes also passed the short-limit test on an existing file. The checker separately exercised 4,096 and 4,097 windows. A preliminary 10 GiB regular-file run was stopped because it caused disk contention. The pipe exercises the ordinary read and write path. It cannot check Linux file-to-file range copying beyond 4 GiB. We also checked a 5 GiB regular file on tmpfs with each build, including reads and writes across 4 GiB and preservation of a pre-existing output at one byte short. The large streamed runs do not establish disk throughput or prove a 65 GiB arbitrary update fits in 1 GiB. See the [recorded counts](../reports/public/large-checks.txt).

The optimized file code still uses the proved memory decoder for dense patches. See the [scope and memory assumptions](../PROOF_SCOPE.md) for what the proof covers.

## Independent windows

The [follow-up builds](../reports/updates/builds.sha256) passed the full verification script with AVX-512 enabled. The file checks increased from 53 to 62, bringing the total to 8,987 checks per executable. All three executables reconstructed the eight original release pairs byte for byte under a fixed 2 GiB output limit. These runs used Linux on the Geekom. The earlier Mac and 65 GiB results belong to the preceding build.

The [new test](../scripts/check-files.py) combines a 192 MiB source, a 436,305-byte patch and 73,588,795 bytes of expected output. It builds the answer directly. Both reference decoders matched it. The test covers empty and unequal windows, overlapping copies, a shifted source after an insertion, a deletion that restores alignment, a partial read-ahead hit and a final source read ending at EOF. It runs with one, two and four available CPUs, normal affinity and denied thread creation. It also checks a linked output, a short capacity, a late invalid address and a write stopped by a file size limit.

In disposable copies, removing the source alignment condition broke the proof of `reusable`. Reusing every prefetched range in the caller broke the file test at byte 3,087. Starting a worker at the wrong output offset also failed the byte comparison. The separate planner and reference mutations still failed their proof and live checks. The [proof scope](../PROOF_SCOPE.md) distinguishes the arithmetic guarantee from the tested file operations.

## Dense updates

The [dense-update executables](../reports/dense/builds.sha256) passed the full Linux verification script with AVX-512 enabled. We then expanded the [dense window checks](../scripts/check-dense-windows.py) from 16 to 19 and ran the expanded set against all three unchanged binaries. Counting this set once alongside the 8,987 earlier checks gives 9,006 checks per executable on the Geekom. The CPU-specific cases need at least eight available CPUs, Linux process I/O counters and permission to turn off transparent huge pages for a test process. The test that refuses worker creation runs under an unprivileged user.

Each executable also reconstructed all eight release targets byte for byte and streamed 5 GiB to an independent checker. A separate run of 4,096 seeded random patches passed 24,576 candidate checks, covering all 256 opcodes. Seeds 393717326 through 393721421 are reproducible with `python3 -B scripts/check-random.py --seed 393717326 --cases 4096`. These counts include multiple limits and CPU settings for the same input.

The dense tests compare the output against separately constructed bytes. The first patch also has a pinned xdelta3 cross-check. Cases include late errors, competing errors, a short capacity, same-file and hard-linked outputs, failure to spawn, a named pipe and a full device. The larger test verifies worker byte counts on eight CPUs and exercises a partial worker write. The test with ordinary memory pages changes only the benchmark process.

We changed temporary copies to check that the proofs and tests could catch plausible mistakes. Removing the source boundary check in the validator broke the instruction proof. Ignoring the offset alignment broke the read-ahead proof. Omitting a read offset or starting a worker at the wrong file position failed byte comparisons. The altered reference data slice failed 29 AnTT checks, and changing the reference's boundary error caused three live oracle mismatches. See the [scope of the guarantees](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/blob/v0.1.0/PROOF_SCOPE.md#checking-an-independent-window-without-allocating-its-output).

## Release candidate 1

The 0.1.0 release uses the same three executables as release candidate 1. We ran the [release binaries](../reports/rc1/builds.sha256) on three machines. The [machine log](../reports/rc1/machines.csv) records hashes and the scope of each count. The Mac and Windows tests used the same Linux executables. They checked compatibility. Only the Geekom supplied the speed measurements.

### Native Linux

The [verification script](../scripts/verify.sh) passed with AVX-512 enabled, including all three proof verdict comparisons. Each executable passed the 9,006 existing checks and all 17 [single-CPU reuse checks](../scripts/check-reuse.py), giving 9,023 checks per executable. The final full run reproduced the original binary hashes after the suite expanded from seven reuse checks. All three matched the expected outputs of [eight updates](../reports/rc1/file-checks.csv) and [19 upstream examples](../reports/rc1/upstream.csv). On each build, a separate checker read all 69,793,218,560 bytes of a 65 GiB stream. The destination remained intact when the output limit was one byte short.

A [randomized run](../scripts/check-random.py) used 8,192 seeds starting at 393891091. It covered all 256 opcodes, with 1,557,508 opcode choices. Open-VCDIFF checked 3,142 valid patches and xdelta3 checked 5,050. Each Rattle build ran each patch with the exact output limit and again with one byte less. All 49,152 checks passed.

Each [scalar](../reports/rc1/scalar.csv), [AVX2](../reports/rc1/avx2.csv) and [AVX-512](../reports/rc1/avx512.csv) report passed 361 public fixture checks. Those rows include repeated cases, 201 expected rejections and 160 successful decodes. Of the successes, 38 used original patches and 122 used [converted or newly encoded patches](../reports/public/README.md). A rejection counts only when it matches the expected behavior and leaves existing output alone.

We also checked deliberately broken copies. Changing the start of a dictionary or accepting a nonzero compression flag failed the corresponding proof. Damaging the reference data split broke 29 AnTT checks. Changing the boundary error produced three live oracle mismatches. Shifting a reader by one byte failed the comparison at window 8. Keeping the wrong bytes when moving the cache failed at window 10 with large pages disabled. Window numbers start at zero. Removing the source check on a zero-length dictionary incorrectly accepted an offset beyond the end of the file. The expanded suite caught all three bad readers on rerun.

The [packaging script](../scripts/package-release.py) produced identical archives in two directories. After extraction, all internal checksums matched. The three commands passed the bundled 47-case oracle again and reproduced the example output. The pinned reference tools also decoded the example correctly.

### Apple M3 Mac

A temporary ARM Linux guest with 512 MiB of RAM and one CPU ran scalar and AVX2 under Rosetta. Each executable passed 19 examples, GNU Make and curl updates, 361 public checks and 444 additional cases. The additional set combined 115 generated patches with all 47 fixtures and 282 seeded single-bit changes. That gave 265 correct decodes and 561 expected rejections per executable. The guest checked exit codes, error text and unchanged files on rejection. All 1,652 checks passed. The guest shut down and the test files were removed.

### Intel Windows PC

A temporary Alpine 3.25.1 environment under WSL2 ran scalar and AVX2 on an i5-12500H. Each passed the 8,404 checks detailed in the machine log, plus the original seven reuse checks in two memory page modes. Both also streamed 5 GiB correctly and reproduced all 468,835,840 bytes of the Go 1.19.3 target. The worker paused under memory pressure and resumed the remaining checks in smaller groups. It skipped timing after available RAM fell to 2,227 MiB. We removed the temporary guest and its files. The [earlier Windows timings](../reports/dense/README.md#windows-host) belong to the preceding build.

## Final 0.1.0 package checks

The extracted executables matched the published hashes. All three passed the 9,023 checks above again on Linux, including the eight-CPU tests for concurrent writes. These counts include the same cases at different output limits and CPU settings.

The [package test](../scripts/check-release.py) added 20,721 checks across the three programs.

- Each program received every possible shorter prefix of the 47 fixtures. Of 891 cuts, 886 produced the expected error and five produced a valid shorter file. VCDIFF can end after any complete window. Check the final file against the publisher's expected hash to detect a missing last window.
- Each program rejected all 256 possible single-byte endings added to each of 22 valid patches. The tests checked the error message and confirmed the existing output stayed intact.
- xdelta3 and Open-VCDIFF each created 96 patches. The inputs covered edits, rotations and repeated patterns at sizes between one byte and 8 MiB plus one byte. All three programs reproduced every target with an exact output limit and rejected a limit one byte too small.

Another 4,096 generated patches exercised all 256 opcodes. All 24,576 checks passed. The test used the same three binaries under their build names.

To repeat these tests, install the pinned reference programs in `build/references/` and run from the project root after verification and packaging. Omit `--avx512` from the first test on a machine without the required instructions. The random test requires all three builds and a compatible CPU.

```sh
tar -xzf build/release/rattle-vc-diff-0.1.0-linux-x86_64.tar.gz -C build/release
python3 scripts/check-release.py build/release/rattle-vc-diff-0.1.0-linux-x86_64/bin --avx512
python3 scripts/check-random.py --seed 987124953 --cases 4096
```

## Linux 0.2 development builds 3 and 4

The [R3 report](../reports/v02/r3/README.md) records the initial tests of block reuse. The [R4 report](../reports/v02/r4/README.md) covers the revised reader, writer and same-machine comparisons against 0.1.0. See the [repeat instructions](../reports/v02/r4/reproduce.md). The [block tests](../scripts/check-blocks.py) force reads that cross an output buffer boundary, including overlapping copies. They also fill both deferred queues, reuse a write-only destination and force a file size error while a writer and reader are working together. A timeout, a wrong exit code or different bytes fail the test. The proof and the file tests have [different scopes](../PROOF_SCOPE.md).
