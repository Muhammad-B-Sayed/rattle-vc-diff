# Rattle VCDIFF for macOS and Windows

[Download for Apple silicon](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0-preview.3/rattle-vcdiff-native-0.1.0-preview.3-macos-arm64.tar.gz) · [Download for Windows x64](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/download/v0.1.0-preview.3/rattle-vcdiff-native-0.1.0-preview.3-windows-x86_64.zip) · [Release notes and checksums](https://github.com/Muhammad-B-Sayed/rattle-vc-diff/releases/tag/v0.1.0-preview.3)

This command-line tool applies a VCDIFF patch to an older copy of a file. Both programs run directly on the operating system without Linux, Rattle or Rust installed.

**0.1.0-preview.3** is a single-threaded Rust translation. The Linux release's mathematical proofs and speed results cover the Rattle builds only. See the [test record](verification.md) for the checks on these two programs.

## Try the example

Unpack the archive for the computer. Open a terminal in the extracted folder.

On a Mac with Apple silicon, run these commands in Terminal.

```sh
./rattle-vcdiff-native example/old.txt example/change.vcdiff hello.txt
cat hello.txt
```

On Windows x64, run these commands in PowerShell.

```powershell
.\rattle-vcdiff-native.exe example/old.txt example/change.vcdiff hello.txt
Get-Content hello.txt
```

The new file should contain `Hello, world!` and a newline. Both programs are command-line tools. The Mac binary has an ad hoc signature and no Apple notarization. The Windows binary has no publisher signature.

## Apply an update

```text
rattle-vcdiff-native SOURCE PATCH OUTPUT [CAPACITY_BYTES]
```

Use the exact original file the patch expects. Pick a new output path. The fourth argument limits the size of the result. It defaults to 64 MiB. For a 1 GiB limit, pass `1073741824`.

The [supported format](../COMPATIBILITY.md) is uncompressed VCDIFF version 0 with the default code table. It supports overlapping copies and earlier target windows. It rejects custom tables, extra headers and embedded checksums. To create a compatible patch, run the following command with the `XDELTA` environment variable unset.

```sh
xdelta3 -e -D -S none -A -n -s old.bin new.bin update.vcdiff
```

Verify the result against the publisher's hash before using it. A wrong source file can produce wrong bytes. A patch cut off between complete windows can produce a shorter file without a decode error.

| Exit | Meaning |
| ---: | --- |
| 0 | The decoder finished. |
| 1 | The patch failed a format check or exceeded the output limit. An existing output stays intact. |
| 2 | The arguments were invalid. |
| 3 | A file operation failed. The output can be incomplete. |

## What changed

Preview 3 fixes a Windows file error when using `NUL` as an empty source or as the destination of a large update. It checks the open file before treating it as a device. A regular file called `NUL` on a Mac still works like any other file.

The first build kept the result and each selected source segment in memory. Large updates now read only the required parts of regular source files. The program checks the patch before writing, then builds the result in 2 MiB blocks, or 8 MiB blocks when earlier output is needed. It can read older bytes back from disk. Short source reads share an 8 MiB cache. Small, dense patches can take a shorter path using up to 16 MiB each for the source and result.

The entire patch still has to fit in memory. The output limit does not cap memory use. Input streams without a known size are buffered. Large updates that overwrite the source can need a temporary file as big as the result. Some non-seekable outputs need the same space. File writes are not atomic.

## Build from source

The [generator](generate.py) checks ten Rattle source files against their recorded hashes before translating the scalar decoder and instruction reader into [Rust](src/core.rs). The [file handling](src/stream.rs) is separate Rust code. Regenerate only after reviewing changes to those inputs.

From the project root, check the translation with `python3 native/generate.py --check`. To build the supplied Rust sources, use Rust 1.101.0 in the `native` directory. There are no external Cargo dependencies.

```sh
cargo build --release --locked --offline -j 1
cargo test --release --locked --offline -j 1
```

On Windows, use the x64 MSVC toolchain with the C++ build tools installed. Set the following variable in PowerShell before running both commands to include the C runtime in the executable.

```powershell
$env:RUSTFLAGS = "-C target-feature=+crt-static"
```

The executable is in `target/release/`. Run it with `--help` for usage or `--version` to check the build.
