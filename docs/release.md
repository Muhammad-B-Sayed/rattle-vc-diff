# Rattle VCDIFF 0.2.0 for Linux

Use `bin/rattle-vcdiff` to rebuild a file from an older version and a VCDIFF patch. It runs on Linux on an x86-64-v3 processor. The executable runs without Rattle, Bazel or a proof checker.

## Try it

After unpacking the archive, open its directory and run these commands. The example patch copies the greeting from the original file and adds the rest of the sentence.

```sh
sha256sum -c SHA256SUMS
bin/rattle-vcdiff example/old.txt example/change.vcdiff hello.txt
cmp example/expected.txt hello.txt
cat hello.txt
```

The last command prints `Hello, world!`.

## Apply an update

```sh
bin/rattle-vcdiff old.bin update.vcdiff new.bin --max-output-bytes 1073741824
```

Use a new output path. The limit counts output bytes. A final byte count without the option name also works. This example allows up to 1 GiB. The default is 64 MiB. Some patches need the whole old file and the whole result in memory. Keep both inputs and the output path free of other writers and check the finished file against the publisher's expected digest.

This version accepts the uncompressed v0 profile in SPEC.md, including overlapping copies. It skips app metadata and verifies each xdelta3 window checksum present. A mismatch returns `ChecksumMismatch`.

Every encoded number, including a source segment's starting offset, must be below 4 GiB. The maximum is 4,294,967,295. Multiple windows can produce a larger file. Custom code tables and secondary compression such as DJW, FGK and LZMA are unsupported.

To create a compatible patch, unset `XDELTA` and disable secondary compression. The following command preserves the file bytes and keeps the checksums.

```sh
xdelta3 -e -D -S none -s old.bin new.bin update.vcdiff
```

Exit codes are 0 for success, 1 for a decode failure, 2 for usage and 3 for an I/O failure. A rejected patch leaves an existing file alone. An I/O error during a write may leave a partial output.

## Choose a program

Start with **`bin/rattle-vcdiff`**. It had the highest median throughput across the 20 in-memory tests on a Ryzen 9 8945HS. The reports call its copy strategy `scalar`. It already uses AVX2 for Adler-32. When a patch repeats a pattern, the default can double the amount copied at each step.

The two alternatives use fixed blocks for long copies within the output. Each full block calls a separate routine. That overhead can outweigh the benefit of wider instructions. The best choice for a particular patch can vary.

- `bin/rattle-vcdiff-avx2` uses 32-byte blocks and requires x86-64-v3, like the default.
- `bin/rattle-vcdiff-avx512` uses 64-byte blocks and requires x86-64-v4 with VBMI, VBMI2, VNNI and VPOPCNTDQ.

A proof checker verified the three in-memory decoder cores against the same reference. The tests separately cover the file operations, memory reuse and parallel execution. The reference can still contain mistakes. This research release has no production audit. See LICENSE for the Apache 2.0 terms. The build and verification tools are pinned in UPSTREAM.lock. The notices cover the Rattle toolchain and its upstream library sources.
