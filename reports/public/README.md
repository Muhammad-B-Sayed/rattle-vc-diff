# Public patch and file checks

December 26, 2026. These checks, including the Mac replay, used the [three executables](programs.sha256) built before the independent-window optimization. See the [later build and its own tests](../updates/README.md). A successful decode requires the exact expected bytes. We keep unsupported formats, invalid files and disagreements separate. Several projects publish the same inputs.

## Original patches

The [public fixture checker](../../scripts/check-public-patches.py) collects 239 examples from 15 suites. There are 219 distinct patch byte sequences and 222 distinct combinations of source, patch and expected answer. The biggest single collection of ready-made tests we replayed was [Ably's suite](https://github.com/ably/vcdiff-tests/tree/b4f94c862a175268c7e7c5a848be462fd9f045e1), with 88 examples. The counts below are per executable. Compare the full [scalar](scalar.csv), [AVX2](avx2.csv) and [AVX-512](avx512.csv) logs.

| Original input | Count | Observed behavior |
|---|---:|---|
| Valid standard examples with known answers | 38 | All 38 matched, including 30 different patch streams. |
| Expected refusals or no assigned output | 76 | All rejected. 28 hit an unsupported feature or version first. |
| Known answers requiring extensions | 122 | 113 feature refusals and 9 version refusals. |
| Disputed Rust examples | 3 | All rejected. Google's decoder also rejected these. |

A refusal check requires exit code 1, a known diagnostic and preservation of an existing output file. For general negative cases we don't infer which instruction the decoder reached from a fixture name. An earlier error can take precedence.

The [ThinkingJoules tests](https://github.com/ThinkingJoules/vcdiff-utils/blob/e4a4cf5f55f4c3c39920efc814219e6cb00c4b1d/vcdiff-decoder/src/lib.rs#L428-L620) expect four successes. Only `test_complex_apply` agreed. The [standard code table](https://www.rfc-editor.org/rfc/rfc3284.html#section-5.6) makes opcode 183 consume three literal bytes in `test_src_apply`, with only two left. In `test_kitchen_sink`, six bytes plus a copy of three cannot fit in eight. The other kitchen example asks for seven plus twelve bytes in fourteen. The CSV preserves the original target hashes and marks all three conflicts. The recorded pass checks the project's rejection rule. It does not mean the upstream expectation passed.

## What conversion accomplished

Every known-answer example requiring an extension also got a separate test in the supported format. This does not add support for any extension in the decoder.

| CSV form | Cases | Distinct patch streams | Method |
|---|---:|---:|---|
| projected | 68 | 59 | Remove application headers and four-byte xdelta checksums after checking them against the known output. Keep instruction, address and data bytes. |
| recoded | 37 | 26 | Use pinned xdelta3 recode to remove secondary encoding and metadata. Four Snowflake examples use the matching uncompressed original as their source. |
| reencoded | 17 | 7 | Generate a new patch from the source and known target. This tests the file pair only. The originals use version S, custom code tables or FGK compression. |

All 122 produced the expected bytes. The 361 rows together contain 304 different input and answer combinations. Duplicates across forms or repositories have a `duplicate_of` entry. Ably alone contributed 55 positives. Three worked unchanged and 52 needed projection. Its other 33 examples expected rejection.

The runner pins the downloads and byte counts. It reads the published bytes or rebuilds the expected data from the original recipes for [Frit](https://github.com/Ferroin/frit/blob/ecb7dd85902086292a7f08be99d81f71f15460a4/tests/core/file/patch/test_vcdiff.py), [godelta](https://github.com/PeronGH/godelta/blob/2911ea673400749118c6051115fe4631dc38b35b/util_test.go) and [Haritos](https://github.com/haritos90/rom-patcher/blob/525738c1411a7e82292cd739db945f55093c693a/tests/common/mod.rs). We did not run every test in each upstream repository. GitHub rate limits also prevented a complete project census.

Separately, [19 positive examples](upstream.csv) from [xdelta3 and Google open-vcdiff](../../scripts/check-upstream/README.md) passed on each build. Twelve contain published patch bytes. Seven supply inputs and answers for a pinned encoder. These are 18 distinct inputs. One more example appears twice.

## Mac compatibility check

On an Apple M3 Mac with 8 GiB of memory, both the scalar and AVX2 Linux executables passed 382 checks each. These were the same [verified binaries](programs.sha256) used on the Geekom. [Apple Rosetta](https://developer.apple.com/documentation/virtualization/running-intel-binaries-in-linux-vms) ran them inside a temporary ARM Linux virtual machine with one CPU and 512 MiB of memory. This checks the Linux binaries under translation. It says nothing about native macOS speed or AVX-512.

Each build passed the 19 upstream examples, the [GNU Make and curl updates](../expanded/inputs.csv) and all 361 rows of the public fixture check. Of those 361, 160 produced the expected bytes, including the 122 converted inputs. The other 201 produced the same error as on Linux and preserved an existing output file. We checked the results against the recorded hashes and diagnostics. The counts include repeated inputs.

The Geekom build of Lotlab stopped on an illegal instruction. A second build of the same sources for generic x86-64 passed Make and curl. Neither run contributed to the [speed comparison](speed.md). See the [Mac test log](mac.txt).

## Public file collections

[All 225 generated cases](corpora.csv) record the three input hashes, sizes, encoder and results. The 81 file entries represent 70 distinct targets, 190 distinct patch byte streams and 6,487,335,701 bytes across distinct target files. Counting multiple encodings and repeats gives 9,137,928,530 bytes of expected output per build.

- All 58 data files from the [zlib-ng collection](https://github.com/zlib-ng/corpora/tree/fd01e05b0e8d1736e7178427297f3790402d4bf4), including its Calgary, Canterbury, Artificial, Large, Silesia, Snappy, neuro and miscellaneous groups. Canterbury's own download endpoint returned HTTP 503.
- All 12 files in the [original Silesia ZIP](https://sun.aei.polsl.pl/~sdeor/index.php?page=silesia). Two text files differ from the mirrored versions.
- The kernel and coreutils histories from [Pizza & Chili](https://pizzachili.dcc.uchile.cl/repcorpus/real/) and the full billion-byte [enwik9](https://mattmahoney.net/dc/textdata.html).
- Seven version pairs from the [HDiffPatch comparison](https://github.com/sisong/HDiffPatch#hdiffpatch-vs-bsdiff4--xdelta3), plus [Linux 6.12.1 to 6.12.2](https://cdn.kernel.org/pub/linux/kernel/v6.x/). The bundled HDiffPatch archive returned HTTP 403. We downloaded curl, FFmpeg, PostgreSQL, Go, TensorFlow, GCC and Linux 5 directly. This covers seven of the twenty listed pairs. Release packaging can differ. We record the exact [downloads](../../scripts/corpora.csv).

Each standalone file is the unchanged target. The runner rotates alternating 64 KiB blocks and flips a byte per block to create an older version. It tests xdelta3 and Google encodings. The latter uses up to 8 MiB of dictionary and allows target matches. Small files also get a source-free xdelta3 encoding. For release pairs we instead use the complete uncompressed tar archives, headers included, and the original earlier version as the dictionary. All eight pairs use xdelta3. The curl 7.85.0 to 7.86.0 pair also uses Google. The largest real target was 1,546,291,200 bytes. The runner compares each encoder's own decode and all three local decodes with the original target. It passes the exact output limit, which allows files larger than the command's 64 MiB default.

## Reproduction

Run these optional checks from the project root with Python 3.11 or later on Linux with AVX-512 support. Build the [pinned tools](../../UPSTREAM.lock) and run [verification](../../scripts/verify.sh) first. The full collection downloads about 1.8 GiB and uses several GiB of temporary space. The large generated tests stream their output by default. Run one command at a time.

```sh
work=$(mktemp -d build/public.XXXXXXXX)
for v in scalar avx2 avx512; do
  nice -n 15 ionice -c 3 python3 -B scripts/check-public-patches.py \
    --candidate "build/verified/$v" --cache "$work/vectors" --translate --csv "$work/$v.csv"
  nice -n 15 ionice -c 3 python3 -B scripts/check-large.py \
    --candidate "build/verified/$v" --work-dir "$work" --gib 65
done
nice -n 15 ionice -c 3 python3 -B scripts/check-corpora.py \
  --cache "$work/downloads" --fetch --output "$work/files.csv"
nice -n 15 ionice -c 3 python3 -B scripts/check-random.py --seed 4096397997 --cases 16384
```

For the 5 GiB regular-file check, use `--gib 5 --file` with a tmpfs working directory and ample free memory. The third-party fixtures remain outside the repository. See the [upstream example commands](../../scripts/check-upstream/README.md) and [verification notes](../../docs/verification.md) for the remaining checks.
