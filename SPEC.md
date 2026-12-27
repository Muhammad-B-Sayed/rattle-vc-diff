# RFC 3284 VCDIFF Profile & Specification Decisions

This document defines the exact **Profile v0** of [RFC 3284 (The VCDIFF Generic Differencing and Compression Data Format)](https://www.rfc-editor.org/rfc/rfc3284.html) implemented and proved by `rattle-vcdiff`.

## Supported Profile (v0)

- **Header:** Magic bytes `0xD6 0xC3 0xC4`, version byte `0x00`.
- **Hdr_Indicator:** Must be `0x00` in v0 (`VCD_DECOMPRESS`, `VCD_CODETABLE`, and `VCD_APPHEADER` return `Error::UnsupportedFeature`).
- **Windows:** One or more windows with `VCD_SOURCE` (`0x01`), `VCD_TARGET` (`0x02`), or no source segment (`0x00`). `VCD_ADLER32` (`0x04`) checksum extension is explicitly tracked as a documented v0.2 milestone (returns `Error::UnsupportedFeature` in v0.1).
- **Delta Indicator:** Must be `0x00` in v0 (uncompressed data/instruction/address sections).
- **Default Code Table:** Full 256-entry RFC 3284 Section 5.6 default instruction table (single and paired `ADD`, `RUN`, `COPY` instructions).
- **Address Cache:** Default `s_near = 4`, `s_same = 3`, supporting `VCD_SELF` (mode 0), `VCD_HERE` (mode 1), `NEAR` (modes 2..5), and `SAME` (modes 6..8).
- **Resource Bounds:** Caller-supplied source slice `&[u8]`, patch slice `&[u8]`, and pre-allocated output buffer `&mut [u8]`. No dynamic heap allocation inside the core decoder.

The executable reference in `format/` uses vectors for clarity. The allocation rule applies to the decoder implementations. They all use the same reference result.

## Explicit Specification Disagreement Decisions

### 1. `COPY` Spanning Source Segment into Target Segment (RFC 3284 Section 5.3)
- **RFC 3284 text:** A `COPY` instruction's copied substring must lie **entirely within** the source segment `[0, source_len)` OR **entirely within** the target segment `[source_len, source_len + here)`.
- **Real-world disagreement:**
  - `xdelta3` (`xdelta3-decode.h`) strictly enforces this and rejects cross-boundary copies.
  - Google's `open-vcdiff` (`vcdecoder.cc`) permits a `COPY` starting in source and continuing into target.
- **`rattle-vcdiff` decision:** **Strict RFC 3284 / `xdelta3` semantics** — reject cross-boundary `COPY` with `Error::CrossSegmentCopy`. Documented and tested in `corpus/rfc3284/cross_segment_copy.json` against both references.

### 2. Overlapping Target `COPY` (Self-Referential Run Expansion)
- **RFC 3284 Section 5.3:** A `COPY` inside the target segment may start at `addr < here` with `addr + size > here`. Bytes written earlier in the same `COPY` become immediately visible to subsequent bytes of that `COPY` (byte-by-byte semantics: `ab` + copy 6 from 0 → `abababab`).
- **Proof obligation:** Every optimized variant (word-doubling, AVX2, AVX-512) must prove byte-for-byte equivalence to the recursive/byte-by-byte abstract model in `format/`.

### 3. Integer Overflow & Varint Canonical Form
- RFC 3284 Section 2 base-128 big-endian integers: decoded value must fit in `u32` (for window/section sizes) without overflow. Non-terminating varints at EOF return `Error::TruncatedVarint`; values exceeding `u32::MAX` return `Error::IntegerOverflow`.
- Leading zero groups are allowed. Check overflow when a new byte arrives. If the available groups fit and the next byte is missing, report truncation.

### 4. Window and output limits

Read each integer within its enclosing section. Check unsupported window flags before conflicting sources, then validate the segment, delta and section lengths. A window must consume every data and address byte and produce exactly its declared target length.

After checking the window layout, compare its target length to the remaining output space. Return `OutputTooSmall` if the window cannot fit. This check precedes any instruction error in that window and any error in a later window. Within an instruction, check the size against the declared target length before reading its data or address. Report a wrong final output length before unused section bytes.
