# Compatibility Matrix — rattle-vcdiff

| Feature | RFC 3284 Section | Status | Notes |
|---|---|---|---|
| VCDIFF v0 magic & header (`0xD6 0xC3 0xC4 0x00`) | §4.1 | Planned (Phase 2) | Rejects non-zero version |
| Base-128 big-endian variable-length integers | §2 | Planned (Phase 1) | Checked for EOF and `u32` overflow |
| `VCD_SOURCE` (`0x01`) / `VCD_TARGET` (`0x02`) windows | §4.2 | Planned (Phase 2) | |
| Default 256-entry instruction code table | §5.6 | Planned (Phase 6) | Single & paired instructions |
| `ADD`, `RUN`, `COPY` (source & overlapping target) | §5.3 | Planned (Phase 3–4) | Strict rejection of source→target cross-segment `COPY` |
| Address cache (`SELF`, `HERE`, `NEAR[4]`, `SAME[768]`) | §5.3 | Planned (Phase 5) | Default `s_near=4, s_same=3` |
| `VCD_ADLER32` window checksum (`0x04`) | xdelta3 ext | Deferred (v0.2) | Returns `Error::UnsupportedFeature` in v0.1 |
| `VCD_DECOMPRESS` secondary compressors | §4.1 | Deferred | Returns `Error::UnsupportedFeature` |
| `VCD_CODETABLE` custom instruction tables | §4.1 / §7 | Deferred | Returns `Error::UnsupportedFeature` |
| `VCD_APPHEADER` application header | §4.1 | Deferred | Returns `Error::UnsupportedFeature` |
