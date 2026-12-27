# Rattle VCDIFF

Rattle VCDIFF applies a [VCDIFF](https://www.rfc-editor.org/rfc/rfc3284.html) patch to an older file to rebuild the new version.

**Version 0.2 is in development on Linux.** It reads xdelta3 application headers and checks each window's Adler-32 when present. Each encoded number, including a source offset, is limited to 4,294,967,295. A file can be larger than 4 GiB if every individual field fits. [Compatibility and limits](COMPATIBILITY.md)

The downloads and demo below cover version 0.1.

| Download | Version | SHA-256 |
| --- | --- | --- |
| [Linux x86-64](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0/rattle-vc-diff-0.1.0-linux-x86_64.tar.gz) | 0.1.0 stable | [Checksum](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0/rattle-vc-diff-0.1.0-linux-x86_64.tar.gz.sha256) |
| [macOS, Apple silicon](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0-preview.3/rattle-vcdiff-native-0.1.0-preview.3-macos-arm64.tar.gz) | 0.1.0-preview.3 | [Checksum](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0-preview.3/rattle-vcdiff-native-0.1.0-preview.3-macos-arm64.tar.gz.sha256) |
| [Windows x64](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0-preview.3/rattle-vcdiff-native-0.1.0-preview.3-windows-x86_64.zip) | 0.1.0-preview.3 | [Checksum](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0-preview.3/rattle-vcdiff-native-0.1.0-preview.3-windows-x86_64.zip.sha256) |

[Watch the demo](https://drive.google.com/file/d/1yi-Yhc2hbRJqugqiClmOQr6KiQ7Vp9l8/view?usp=sharing) · [Download video (MP4)](https://drive.google.com/uc?export=download&id=1yi-Yhc2hbRJqugqiClmOQr6KiQ7Vp9l8)

The Linux release is written in [Rattle](https://github.com/anthropics/rattle). Version 0.1.0 had the lowest median time in [20 Linux file benchmarks](#performance) on the test computer with large memory pages enabled. Each of its three optimized decoder cores has a [machine-checked proof](#what-the-proofs-cover) that it produces the same results as a simple reference decoder.

The native macOS and Windows previews are Rust translations. Each passed [7,776 patch checks and a 5 GiB file test](native/verification.md). The proofs and speed results apply only to Linux.

[![Watch Rattle VCDIFF apply a software update](docs/demo.webp)](https://drive.google.com/file/d/1yi-Yhc2hbRJqugqiClmOQr6KiQ7Vp9l8/view?usp=sharing)

## Quick start

### macOS and Windows

Unpack the download and open a terminal in the extracted folder. Both previews run without Linux, Rust or Rattle installed. The Mac build has no Apple notarization, and the Windows build has no publisher signature.

On macOS, run this example in Terminal.

```sh
./rattle-vcdiff-native example/old.txt example/change.vcdiff hello.txt
```

On Windows, run it in PowerShell.

```powershell
.\rattle-vcdiff-native.exe example\old.txt example\change.vcdiff hello.txt
```

Open `hello.txt` to see `Hello, world!`. To apply another patch, replace the three paths with the original file, the patch and a new output file. See the [native guide](native/README.md) for size limits and examples.

### Linux

[Release notes](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/tag/v0.1.0) · [Build from source](docs/build.md)

Download the [Linux x86-64 archive](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0/rattle-vc-diff-0.1.0-linux-x86_64.tar.gz) and [checksum](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0/rattle-vc-diff-0.1.0-linux-x86_64.tar.gz.sha256) into the same directory. The standalone program requires an x86-64-v3 CPU with AVX2. It runs without Rattle or Bazel.

```sh
sha256sum -c rattle-vc-diff-0.1.0-linux-x86_64.tar.gz.sha256
tar -xzf rattle-vc-diff-0.1.0-linux-x86_64.tar.gz
cd rattle-vc-diff-0.1.0-linux-x86_64
```

Try the sample patch included in the archive.

```sh
bin/rattle-vcdiff example/old.txt example/change.vcdiff hello.txt
cat hello.txt
# Hello, world!
```

### Apply a patch on Linux

```sh
bin/rattle-vcdiff OLD_FILE PATCH NEW_FILE [MAX_OUTPUT_BYTES]
```

Start with the exact file the patch was made for and choose a new path for the result. The default output limit is 64 MiB. This example raises it to 1 GiB.

```sh
bin/rattle-vcdiff app-v1.bin update.vcdiff app-v2.bin 1073741824
```

Check the finished file against the publisher's hash. A download that stops [between two VCDIFF windows](docs/verification.md#final-010-package-checks) can still produce a valid but shorter file.

### Create a compatible patch with xdelta3

Rattle VCDIFF applies patches. To make one, run [xdelta3](https://github.com/jmacd/xdelta) with the `XDELTA` environment variable unset.

```sh
xdelta3 -e -D -S none -A -n -s app-v1.bin app-v2.bin update.vcdiff
```

This command works with every download above. With a Linux **0.2 source build**, leave the metadata and checksum enabled instead.

```sh
xdelta3 -e -S none -s app-v1.bin app-v2.bin update.vcdiff
build/v02/verified/scalar app-v1.bin update.vcdiff app-v2.bin --max-output-bytes 1073741824
```

Keep `-S none`. The pinned xdelta3 encoder can otherwise add LZMA compression. The output limit defaults to 64 MiB and accepts either the named option above or a final byte count. A bad window checksum reports `ChecksumMismatch`. Still check the finished file against the publisher's digest.

## Performance

These results describe the released Linux 0.1.0 binaries. The [0.2 test report](reports/v02/r4/README.md) covers both memory page settings, cold file reads and CPU time. The [benchmark protocol](benchmarks/matrix/README.md) explains how to reproduce the tests.

Rattle VCDIFF applied a **45 MB patch** to the Go 1.19.2 archive and rebuilt the **469 MB** Go 1.19.3 archive in **190 ms**. Lotlab rxdelta took 250 ms, xdelta3 took 401 ms and Google Open-VCDIFF took 1,331 ms. All four produced identical files. These are [median times over five runs](reports/rc1/README.md#eight-software-updates).

The [20-patch benchmark](reports/rc1/README.md#twenty-patches) covers a mix of software updates and generated test cases. It measures the time to read the files, apply the patch and write the result. Download time and the rest of installation are outside the measurement.

| Compared with | Rattle VCDIFF speed | Patches won |
| --- | ---: | ---: |
| [xdelta3](https://github.com/jmacd/xdelta) | 3.02× | 20/20 |
| [Google Open-VCDIFF](https://github.com/google/open-vcdiff) | 5.56× | 20/20 |
| [xdelta-rs](https://crates.io/crates/xdelta-rs) | 2.83× | 20/20 |
| [Lotlab rxdelta](https://github.com/Lotlab/rxdelta3) | 1.77× | 20/20 |

<details>
<summary>How the comparison works</summary>

The December 2026 tests ran on a Ryzen 9 8945HS under Linux with files already in the operating system's cache. Each of the four comparisons above used 20 timed runs per tool per patch. The overall speed ratio is the geometric mean of the 20 ratios of median times. That gives a small patch the same weight as a large one.

The [original comparison](reports/rc1/README.md#wider-field) covered 26 rival configurations. [Five more decoders](reports/field/README.md) brought the total to 31. Only correct results counted toward the timing for each patch. Rattle VCDIFF had the lowest median time on all 20 patches.

Results depend on the machine and settings. On the Go update, [disabling large memory pages](reports/rc1/README.md#where-the-result-changes) gave Lotlab a small lead. Rattle VCDIFF can use more CPU time and memory to finish sooner.

[Raw timings](reports/rc1/normal-runs.csv) · [Recalculate the results](benchmarks/check-report.py) · [Run the benchmarks](benchmarks/README.md)

</details>

### Linux 0.2 development results

The [fourth build](reports/v02/r4/README.md) ran against 0.1.0, the second development build and Lotlab on the same machine. On eight release updates, its geometric mean speed relative to 0.1.0 was **1.15×** with normal memory settings and **1.52×** with large pages disabled. It rebuilt Linux 5 in 788 ms, down from 1,332 ms, while peak resident memory fell from 1,300 MiB to 180 MiB.

Across all 28 patches, the gains over 0.1.0 were smaller, at 1.05× and 1.20× respectively. The fourth build beat Lotlab on all 28 under both memory policies. These runs used cached inputs, memory-backed output and up to three logical CPUs on a Ryzen 9 8945HS.

The lead depends on the workload. With one CPU and large pages disabled, Lotlab won seven of the 28 AMD tests. On a Core i5-12500H running Linux through WSL2, the new build and 0.1.0 were effectively tied across 20 smaller patches with normal memory settings and three CPUs. See the [scores](reports/v02/r4/scores.csv) and [test procedure](reports/v02/r4/reproduce.md).

## What the proofs cover

A VCDIFF instruction can copy bytes that the decoder has just written. Suppose the output starts with `ab` and the next instruction says to copy six bytes from the beginning. Copying the first `ab` makes another pair available to copy. The result is `abababab`.

The [reference decoder](format/src/lib.rt) describes this one byte at a time. The [optimized code](bulk/src/lib.rt) can double a whole block in one step. Rattle's proof checker verifies that the scalar, AVX2 and AVX-512 cores produce the same bytes or report the same error as the reference for every input within the [documented limits](PROOF_SCOPE.md).

The file tool can skip unused parts of the old file and process up to four independent sections at once. Separate tests cover file handling and parallel execution. [Independent tests](oracle/run_diff.py) help catch mistakes in the reference itself. The project has no independent production audit.

## Verification

Each 0.1.0 Linux executable passed 9,023 checks and rebuilt a 65 GiB file that matched the expected output byte for byte. The [verification report](docs/verification.md#release-candidate-1) covers damaged patches, output limits and tests of the Linux binaries on Windows via WSL2 and on an Apple Silicon Mac via a Linux virtual machine.

Each Linux 0.2 candidate executable also passed the 65 GiB test. The [fourth build](reports/v02/r4/README.md#verified-output) passed 98,304 randomized checks across the three programs. The extracted package passed another 28,500 checks.

Run these commands from the repository root to check both sets of timings and test both patch profiles.

```sh
python3 benchmarks/check-report.py
python3 -B reports/v02/recheck.py
python3 oracle/run_diff.py --selftest
python3 oracle/run_diff.py --selftest --profile v02
```

[Build and test the decoder](docs/build.md) · [Format rules](SPEC.md) · [Public test sets](reports/public/README.md) · [Command reference](docs/release.md)

## License

[Apache License 2.0](LICENSE). Each archive includes the applicable [Linux](NOTICE) or [native](native/NOTICE) notice and third-party licenses.
