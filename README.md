# Rattle VCDIFF

Rattle VCDIFF applies a small patch to an old file to rebuild the new version. A **45 MB patch** turned the Go 1.19.2 archive into the **469 MB** Go 1.19.3 archive in **190 ms** on a Ryzen 9 Linux PC.

[Watch the 54-second demo](https://drive.google.com/file/d/1yi-Yhc2hbRJqugqiClmOQr6KiQ7Vp9l8/view?usp=sharing) · [Download v0.1.0](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/tag/v0.1.0) · [See the test results](reports/rc1/README.md)

[![Watch Rattle VCDIFF rebuild a file and compare patch times](docs/demo.webp)](https://drive.google.com/file/d/1yi-Yhc2hbRJqugqiClmOQr6KiQ7Vp9l8/view?usp=sharing)

## How fast is it?

Rattle VCDIFF finished first on **20 out of 20 Linux benchmarks** in December 2026. The wider comparison covered [26 rival configurations](reports/rc1/README.md#wider-field) in two groups. Some projects appear in multiple modes. Only programs that produced the correct file qualified for timing on that patch.

| Compared with | Rattle VCDIFF relative speed | Rattle VCDIFF wins |
| --- | ---: | ---: |
| xdelta3 | 3.02× | 20/20 |
| Google Open-VCDIFF | 5.56× | 20/20 |
| xdelta-rs | 2.83× | 20/20 |
| Lotlab rxdelta | 1.77× | 20/20 |

The table gives each patch equal weight. Each ratio is the geometric mean of 20 comparisons of median running times, with 20 timed runs per program per patch. The Go example above comes from a separate [five-run test of real updates](reports/rc1/README.md#eight-software-updates).

Timing includes reading the files, applying the patch and writing the result. It excludes downloading and the rest of installation. The tests used warm files on one Ryzen 9 8945HS. [Changing a memory setting](reports/rc1/README.md#where-the-result-changes) gave Lotlab a small lead on Go. Run `python3 benchmarks/check-report.py` to check the numbers against the published timings.

## Try it on Linux

Download the [Linux x86-64 archive](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0/rattle-vc-diff-0.1.0-linux-x86_64.tar.gz) and its [SHA-256 checksum](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0/rattle-vc-diff-0.1.0-linux-x86_64.tar.gz.sha256) into the same directory. The default program requires an x86-64-v3 CPU with AVX2. It runs without Rattle or Bazel.

```sh
sha256sum -c rattle-vc-diff-0.1.0-linux-x86_64.tar.gz.sha256
tar -xzf rattle-vc-diff-0.1.0-linux-x86_64.tar.gz
cd rattle-vc-diff-0.1.0-linux-x86_64
bin/rattle-vcdiff example/old.txt example/change.vcdiff hello.txt
cmp example/expected.txt hello.txt
cat hello.txt
```

The example prints `Hello, world!`. To apply a patch to a larger file, specify the maximum output size in bytes. This command allows up to 1 GiB. The default is 64 MiB.

```sh
bin/rattle-vcdiff original.bin update.vcdiff result.bin 1073741824
```

Check the rebuilt file against the publisher's expected hash. A patch cut off exactly between two complete sections can still be a [valid shorter patch](docs/verification.md#final-010-package-checks).

The decoder supports the [uncompressed VCDIFF v0 profile](COMPATIBILITY.md) with the default code table. Some xdelta3 defaults add unsupported features. The [package guide](docs/release.md) shows how to create a compatible patch. The [Mac and Windows checks](docs/verification.md#release-candidate-1) ran the Linux binaries under Rosetta in a Linux guest and under WSL2, respectively.

## What Rattle checks

[Anthropic's Rattle](https://github.com/anthropics/rattle) is a Rust-like language that lets developers write proofs alongside the code. A simple reference decoder defines which bytes a patch should produce and which error to return if something goes wrong. Rattle's proof checker, AnTT, checks that all three optimized in-memory decoders agree with that reference for every input within the [stated bounds](PROOF_SCOPE.md).

For example, start with `ab` and copy six bytes from offset zero. Each new byte can become part of the next copy. The result must be `abababab`. The proof covers the shortcut that doubles a block instead of copying one byte at a time.

The file tool can skip unused parts of the original file and decode up to four independent sections at once. Separate tests cover file access and parallel execution. The reference itself can have mistakes. This research release has no production audit.

## Build from source

Rattle and Bazel are for building and checking the program. Use the Rattle checkout and Bazel version in [UPSTREAM.lock](UPSTREAM.lock). The workspace expects `../_toolchains/rattle/rattle/build/rattle`. On a fresh machine, [the bootstrap script](scripts/bootstrap-rattle.sh) builds the pinned compiler. Run it separately when the machine has several hours and enough free memory.

```bash
bazel build --jobs=2 //cli:rattle_vcdiff //cli:rattle_vcdiff_avx2
bazel-bin/cli/rattle_vcdiff original.bin update.vcdiff result.bin
bazel-bin/cli/rattle_vcdiff_avx2 original.bin update.vcdiff result.bin 1048576
```

Supply an empty source file for a patch that needs no dictionary. Keep the files stable during the run. The optional fourth argument is a byte limit on the output. The default is 64 MiB. The in-memory fallback estimates the required space from window headers and can retry up to the limit. It reads the whole source. The normal file path only reads the source ranges it needs, with nearby reads grouped together or a heavily reused source segment cached.

The exit code is 0 on success, 1 on a decode error, 2 for bad arguments and 3 for an I/O error. A decode failure prints `ERR:<variant>` to standard error and leaves an existing output file untouched. A write failure can leave a partial file.

The AVX-512 build requires Rattle's x86-64-v4 target with VBMI, VBMI2, VNNI and VPOPCNTDQ. There is no runtime CPU selection. Use the following target only on a compatible machine.

```bash
bazel build --jobs=2 --define=vcdiff=avx512 //cli:rattle_vcdiff_avx512
bazel-bin/cli/rattle_vcdiff_avx512 original.bin update.vcdiff result.bin
```

## Verify

The quick check needs only Python. It uses live `xdelta3` and Google's `vcdiff` when available. Its report marks missing programs as `null`.

```bash
python3 oracle/run_diff.py --selftest
python3 -m unittest discover -s oracle
```

For full verification, build both reference programs at the commits in [UPSTREAM.lock](UPSTREAM.lock). Put their executables at `build/references/xdelta3` and `build/references/vcdiff`. The runner reports paths and versions. It does not fetch tools or verify their source history.

```bash
./scripts/verify.sh             # scalar and AVX2
./scripts/verify.sh --avx512    # include AVX-512 on a compatible host
```

The script builds the programs, checks their proofs and saves the tested binaries under `build/verified/`. Each release executable passed 9,023 checks on Linux. The [verification notes](docs/verification.md#release-candidate-1) cover generated patches, large files and deliberate faults. See the [benchmark instructions](benchmarks/README.md) to repeat the timing runs.

To package the tested 0.1.0 binaries, run `python3 scripts/package-release.py`. It compares their hashes with the [release candidate hashes](reports/rc1/builds.sha256) before writing the archive and checksum to `build/release/`.

## Where to look

- [Supported features](COMPATIBILITY.md) and [error order](SPEC.md) describe the accepted file format. A COPY that starts in the dictionary and ends in the target is rejected. Google's decoder allows it. [The boundary cases](corpus/rfc3284/cross_segment_copy.json) record both answers.
- [The reference](format/src/lib.rt) and [its mathematical definition](format/specs/Window.antt) specify window decoding. [Matches](format/specs/Lemmas.antt) gives the shared proof contract.
- [Integers](integers/src/lib.rt), [addresses](addresses/src/lib.rt) and [instructions](instructions/src/lib.rt) handle individual operations. [The decoder](decoder/src/lib.rt) controls the windows. [Block copies](bulk/src/lib.rt) call [verified vector routines](wide/src/lib.rt).
- [The planner](plan/src/lib.rt) validates a sequence of reads, inserts and repeats. [The file code](files/src/lib.rt) executes it and [the driver](cli/src/driver.rt) handles fallback.
- [The oracle](oracle/run_diff.py) accepts `--corpus PATH`, `--candidate PATH`, `--xdelta3 PATH`, `--open-vcdiff PATH` and `--require-live`. The [original plan](docs/week-1.md), [implementation order](PORTING.md), [decisions](DECISIONS.md) and [pitfalls](docs/pitfalls.md) explain the work.

## License

[Apache License 2.0](LICENSE). The Linux archive includes the [project notice](NOTICE) and the upstream library notices.
