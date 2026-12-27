# Compatibility

All three decoders accept the same [v0 profile](SPEC.md). The CLI expects a complete patch file and a separate source file.

| Feature | Behavior |
|---|---|
| Magic and version | Require `D6 C3 C4 00`, a zero header indicator and at least one window. A window can produce zero bytes. |
| Big-endian base-128 integers | Accept leading zero groups. Distinguish a missing final byte from overflow beyond 32 bits. |
| Windows | Support no dictionary, a source slice or a slice of earlier completed target windows. Reject conflicting flags and invalid bounds. |
| Default code table | Execute all 256 entries, including two operations in one instruction. |
| ADD, RUN and COPY | Allow overlapping target copies. Reject a single copy that crosses from dictionary to target with `CrossSegmentCopy`. |
| Address modes | Support SELF, HERE, four NEAR slots and three SAME banks of 256 entries. Reset them for each window. |
| Output capacity | Reject a window that will not fit with `OutputTooSmall` after validating its layout and before running its instructions. |
| Checksums, application headers, custom tables and secondary compression | Return `UnsupportedFeature`. The xdelta3 Adler-32 extension remains deferred. |

## Differences between reference tools

Google's decoder permits the cross-boundary copy that this profile and xdelta3 reject. The pinned xdelta3 decoder does not implement earlier target windows. Google accepts a header without windows. The [fixed cases](corpus/rfc3284/) give a separate expected result for each known difference.

To create a compatible patch with the pinned xdelta3 encoder, disable the options that add extensions.

```bash
xdelta3 -e -D -S none -A -n -s original.bin result.bin update.vcdiff
```
