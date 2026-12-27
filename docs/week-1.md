# Week 1 plan

This is the original plan. The output and error rules below are now part of [the profile](../SPEC.md). See [verification](verification.md) for the completed work.

The first deliverable is a set of real patch files that can catch a wrong answer before we prove anything about the decoder. This plan leaves the v0 profile and proof scope unchanged.

## Days 1 and 2. Check the oracle

1. Keep the three original smoke cases as fixed bytes and expected results under `corpus/rfc3284/`. Include a hand encoding of the instructions in [RFC 3284 section 3](https://www.rfc-editor.org/rfc/rfc3284.html#section-3) and a patch produced by an external encoder with extensions off. The RFC gives the instructions but leaves the choice of wire bytes to the encoder.
2. Test target overlap, a copy ending exactly at the source boundary, and the same operation crossing it. Exercise SELF, HERE, all four NEAR slots including overwrite, and all three SAME banks including a collision 768 addresses apart. Use different bytes at competing addresses. Check cache reset between windows.
3. Run the Python decoder and a real `xdelta3` process on each case. Compare both to the recorded bytes. Check the precise rejection for the crossing copy. Separately check that the permissive interpretation yields `EFCDEF`, and run Google's `vcdiff` when available. Label simulated and observed results separately.
4. Keep the single-file and candidate commands. Add a directory run and a required live-check mode. Fail on missing required tools or cases, wrong results, unrelated errors, crashes and timeouts. Record the executable version and distinguish installed builds from pinned revisions. Run one process at a time.
5. Check that temporary changes to the expected bytes, cache rules and boundary rule make the tests fail. Review the full diff and rerun the tests after fixes.

The local `xdelta3` is 3.2.2. The pinned sources build as `xdelta3` 3.3.0 and Google's `vcdiff` 0.8.4. Record the tool paths and versions. Check the source revisions separately because version strings alone cannot identify commits.

Record separate expectations for each tool where needed. Check earlier target windows, unsupported extensions, header-only patches, empty windows, leading zero groups, zero-length operations and each family of paired instructions. Require unique case IDs and a fixed expected result. An invalid patch must elicit the expected diagnostic. For a candidate decoder, require exit 1 and `ERR:<variant>` on standard error.

### Cases that distinguish similar mistakes

| Input | What a correct decoder does |
|---|---|
| Write `ab`, then copy six bytes from the start of the target | Returns `abababab`. The last four bytes come from earlier steps of the same copy. |
| Start with source `ABCD`, write `EF`, then copy four bytes starting at 0, 1 or 2 | Offset 0 gives `EFABCD`. The other two must fail in strict mode. Google's interpretation gives `EFBCDE` and `EFCDEF`. Only the address changes. |
| Resolve HERE after adding a byte in the same opcode | Count both the source segment and the added byte when finding the current position. |
| Fill the four NEAR slots, use each with a nonzero distance, then reuse slot 0 | Read the replacement address after the counter wraps. |
| Store addresses in different SAME banks with the same low byte, then overwrite one bank | Read exactly one index byte, even above 127. Keep the other two banks intact. |
| Decode a second window after populating the caches | Start all slots and the next NEAR index at zero. |
| Add one byte and leave one data byte or address unused | Reject the window. Both pinned tools reject these 15-byte patches even though the target length is correct. |

## Day 3. Phase 1 contract for integers/

Read one unsigned number starting at a given byte offset. Each byte contributes seven bits, most significant group first. A clear high bit ends the number.

- **Success.** Define the mathematical reader on the slice beginning at the input offset. Return the value and `next = offset + bytes_consumed`, with `offset < next <= input_length`. Compute the value by multiplying the previous value by 128 and adding each group. Every consumed byte except the last has its high bit set. The last has it clear. The suffix cannot change the answer.
- **Failure.** An exhausted slice, including a start at or beyond its end, gives `TruncatedVarint`. A group that would take the value above 4,294,967,295 gives `IntegerOverflow` before any machine arithmetic wraps. Map the internal errors to these profile names. Check overflow as each group arrives, including before a later end of input.
- **Proof.** At each step the accumulator equals the mathematical value of the consumed groups and fits in 32 bits. Check that it is at most 33,554,431 before multiplying by 128. Even adding 127 then fits. Each read stays inside the supplied slice and decreases the unread byte count. No allocation, panic or unbounded recursion. Use a separate mathematical definition for comparison.
- **Tests.** Cover 0, 127, 128, 16,383, 16,384, the maximum, one above it, missing terminators, nonzero offsets and unread suffixes. The profile does not require shortest encodings. Preserve leading zero groups unless the maintainer decides otherwise. A five-byte cutoff alone would reject such inputs.

Read the next byte before checking whether its group would overflow. For example, `90 80 80 80` and `8f ff ff ff ff` both end too early. One more byte, even zero, changes either result to overflow. Use `TruncatedVarint` for incomplete numbers as specified in `SPEC.md`, and reserve `Truncated` for other missing bytes. Add a small test executable for Phase 1 and another for the Phase 2 reference so neither depends on the Phase 7 CLI.

## Days 4 and 5. Phase 2 contract for format/

Design one simple, total reference decoder and its AnTT mirror, `twin`. The scalar, AVX2 and AVX-512 decoders must all match it. Keep the independent Python tests outside the proof.

1. Check the header, require at least one window, and parse each length within its enclosing slice. Validate source positions against the dictionary or earlier completed target windows. Use remaining lengths for bounds checks. Require the three sections to partition the delta exactly.
2. Reset the caches per window. Interpret both operations of each default table entry in order. Bound every read and write, check address arithmetic before indexing, and update both caches after each decoded address. A source copy must fit in that segment. A target copy must start in bytes already produced and may reuse each byte as soon as it is written.
3. Track input offsets, section cursors, output length and cache state. The output prefix equals all completed windows plus the current window so far. Require exact target length and no leftover data, instructions or addresses. Prove progress by consuming patch bytes, instruction bytes and remaining copy length, even for zero-length operations.
4. Compare header, window bounds, operations, cache changes and final bytes or errors. With enough room, success returns the exact length and bytes and leaves the unused output unchanged. Rejection must match the reference error unless the capacity check below fails first. Keep the core allocation-free.

Use 64-bit positions and cache slots on x86-64. A source length plus a window length can exceed 32 bits even when both fields fit. Check NEAR distances against the space before the current position. Reuse one cache. For `VCD_TARGET`, read the completed prefix of the output while writing only in the current window.

**Proposed proof clause for maintainer review.** A valid patch whose output exceeds capacity must return `OutputTooSmall`. The current top-level theorem leaves this case open. For an invalid patch, return the first error from `twin.decode(source, patch)` unless an earlier capacity check fails. A window that passes framing but does not fit gives `OutputTooSmall` even if its instructions or a later window are invalid. On failure, the bytes already written are unspecified, and all accesses must stay in bounds.

**Proposed error order.** Check unsupported window bits before conflicting sources, then segment bounds, then the delta framing and section sizes. If the declared target length exceeds the remaining output space, return `OutputTooSmall` before executing that window. Check each instruction's size before reading its data or address. Check the final length before unused section bytes. Test exact space, one byte short, and a short buffer combined with each kind of bad input.

## Gates

This week's implementation covers only the oracle and fixtures. Start the Rattle bootstrap only with approval and an idle machine. Read both upstream language guides before writing Rattle or AnTT. Implement Phase 1 first. Require a full proved build and independent tests before Phase 2. At each phase, check that a deliberate implementation error breaks the proof and a changed specification fails the independent tests. After two failures of the same kind, reduce the example and identify the first difference before retrying.
