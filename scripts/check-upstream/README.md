# Positive upstream decoder examples

Run from the repository root on a machine that supports all three verified binaries. The checker needs Python 3.9 or newer and the pinned encoders in `build/references`. It reads two upstream source archives as data and checks their SHA-256 digests. It does not compile upstream code or change the archives.

```sh
cache=$(mktemp -d)
x=3422850e9f60639e9bc4c70d081430967550ad1d
g=868f459a8d815125c2457f8c74b12493853100f9
curl -fsSL --max-filesize 2000000 "https://codeload.github.com/jmacd/xdelta/tar.gz/$x" -o "$cache/$x.tar.gz"
curl -fsSL --max-filesize 2000000 "https://codeload.github.com/google/open-vcdiff/tar.gz/$g" -o "$cache/$g.tar.gz"
python3 -B scripts/check-upstream/check.py --sources "$cache" --output "$cache/results"
```

Reuse the archive directory with a fresh output path for another run. Each row of `status.csv` records the candidate, example, source link and whether the patch came directly from the test or a pinned encoder. Each example directory keeps the dictionary, patch, expected output, actual outputs and diagnostic streams. A pass requires exit zero, empty stdout and stderr, and exact target bytes.

## Scope

The 12 explicit patches come from three [xdelta3 empty-section examples](https://github.com/jmacd/xdelta/blob/3422850e9f60639e9bc4c70d081430967550ad1d/xdelta3/xdelta3-test.h#L3789), Google's [standard fixture](https://github.com/google/open-vcdiff/blob/868f459a8d815125c2457f8c74b12493853100f9/src/vcdecoder_test.cc#L166), its [seven-window fixture](https://github.com/google/open-vcdiff/blob/868f459a8d815125c2457f8c74b12493853100f9/src/vcdecoder4_test.cc#L129) and seven [HTML encoder expectations](https://github.com/google/open-vcdiff/blob/868f459a8d815125c2457f8c74b12493853100f9/src/vcencoder_test.cc#L746). The HTML cases include all published block-size branches, independent of the installed encoder's block size.

Seven round-trip examples define source and target bytes and generate their own patches. The checker uses the pinned CLIs to encode these examples in the standard profile. It preserves the C terminator for arrays whose length includes it. The xdelta3 library cases use the CLI with secondary compression, app headers and checksums disabled. These patches need not match the exact encoding chosen by a library build. The expected bytes always come from upstream examples.

This is a selection of successful standard-format examples. It excludes extensions, header-only inputs, cross-segment copies, malformed inputs, and tests of stream chunk timing. Google command-line examples 29 and 30 select different encoder options but can produce identical input bytes.
