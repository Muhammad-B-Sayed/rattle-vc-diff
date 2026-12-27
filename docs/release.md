# Rattle VCDIFF 0.2 development build 3

This command rebuilds a file using an older version and a VCDIFF patch. It runs on Linux on an x86-64-v3 processor. You only need the executable. You can leave Rattle, Bazel and the proof checker off the machine that applies updates.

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

This version accepts the uncompressed v0 profile in SPEC.md, including overlapping copies. It skips opaque application headers and verifies xdelta3 window checksums. Secondary compression and custom tables are unsupported. Every integer in the patch, including a source segment offset, must fit in 32 bits. To create a compatible patch with xdelta3, use the following command with XDELTA unset.

```sh
xdelta3 -e -D -S none -s old.bin new.bin update.vcdiff
```

Exit codes are 0 for success, 1 for a decode failure, 2 for usage and 3 for an I/O failure. A rejected patch leaves an existing file alone. An I/O error during a write may leave a partial output.

## Choose a program

Start with `bin/rattle-vcdiff`. The name in the repository's test report is `scalar`. Both this and `bin/rattle-vcdiff-avx2` need x86-64-v3. Use `bin/rattle-vcdiff-avx512` only on an x86-64-v4 processor with VBMI, VBMI2, VNNI and VPOPCNTDQ. A wider instruction set does not guarantee a shorter running time.

A proof checker verified the three in-memory decoder cores against the same reference. The tests separately cover the file operations, memory reuse and parallel execution. The reference can still contain mistakes. This research release has no production audit. See LICENSE for the Apache 2.0 terms. The build and verification tools are pinned in UPSTREAM.lock. The notices cover the Rattle toolchain and its upstream library sources.
