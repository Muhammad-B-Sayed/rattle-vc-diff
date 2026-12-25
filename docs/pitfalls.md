# Pitfalls — rattle-vcdiff

Record every subtle Rattle, AnTT, Bazel, or RFC 3284 mistake here in the same commit that fixes it.

- **Do not run `bootstrap.sh` concurrently with other heavy builds.** Bootstrapping `anthropics/rattle` takes ~4–6 hours and ~32 GiB RAM; run it solo with `--jobs=4` on 8-core Ryzen 9 8945HS.
- **Never trust an encoder-decoder round-trip alone.** An encoder and decoder can share the exact same bug and skip legal edge cases (e.g., overlapping target `COPY`, `SAME` cache modulo wrap, or cross-segment boundary checks). Always test the decoder against external RFC fixtures and `xdelta3`.
- **Keep `specs/` and `proofs/` reviewable separately.** When `twin` changes, re-run `oracle/run_diff.py` and spec-mutation tests to ensure the formal spec did not drift from RFC 3284.
