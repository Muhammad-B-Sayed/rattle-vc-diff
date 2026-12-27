# What changed in the first release candidate

A 45,108,410-byte patch updates the 468,796,416-byte Go 1.19.2 archive to Go 1.19.3. The new file is 468,835,840 bytes. A decoder that reads the full source range requested by every window would read about 3.62 GB. Most of those ranges overlap.

We reviewed public projects listed in [awesome-rattle](https://github.com/rattlelang/awesome-rattle) and [rattle-index](https://github.com/safdafang/rattle-index), plus Rattle's own examples. The development comparisons below used separate builds. The [release measurements](../reports/rc1/README.md) identify the final binaries and their results.

## Reuse source memory

[Snap's frame decoder](https://github.com/jiayaoqijia/snap-rattle/blob/a366f9a111a348e93a9a701949a470c2b1db3fed/snap/src/frame.rt) and a [proved ring buffer](https://github.com/ckir/rattle-ring-buffer/blob/37352e93a38751c19e6a36a14b4c1c100dd5fa53/src/main.rt) provided two useful examples of reusing storage. Our format has an extra constraint. A later instruction can still need old bytes.

On one CPU, the previous file path walked the instructions twice. The first pass checked that it was safe to write the destination. The second produced the bytes. The new path finds room for the result inside the allocation that holds the old file. It moves the start of the source far enough to keep all future reads clear of the growing result. It can then decode once and open the destination only after the last window succeeds.

For example, suppose the first window writes 12 bytes and needs old bytes starting at offset 5. Put the old file at least 7 bytes into the buffer. Its byte 5 now sits at position 12, just past the new bytes in positions 0 through 11. We do this calculation for every window and take the largest required lead. The [proved lookup](../files/src/lib.rt) checks the requested position in the remaining buffer. If the lead would exceed a quarter of the source size, we use another path.

On systems with many small memory pages, allocating the whole source at once can be expensive. The second path keeps 160 MiB at most for the source, half for recent history and half for new input. It checks every window first. In development the forced small-page, single-CPU Go run went from 399 ms and 499 MiB to 343 ms and 211 MiB. Lotlab took 241 ms. The memory saving is useful, but that case remains a speed loss. The page-fault count includes startup and planning. It can select a slower layout on some files. A fixed cache budget also trades some unnecessary copying for a simple memory limit.

## Choose the copy width once

Anthropic's [zlib loop](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/examples/zlib/deflate/src/one_table.rt) uses a compile-time step. We made the width of the [decoder](../decoder/src/lib.rt) a compile-time parameter. The proof still applies to all three choices. In two development builds, the scalar instruction loop shrank from 11,685 bytes to 7,757. A smaller loop by itself did not produce a clear timing win.

## What we left out

- [Protobuf's integer reader](https://github.com/IbraheemNofal/rattle-protobuf/blob/a6d46f8e729f106909b81895125071a7cf19ffce/pbwire-rattle/pbwire/src/lib.rt) and [zlib's bit reader](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/examples/zlib/common/src/bits.rt) put common short reads first. Our two- and four-group trials ran slower on the single-CPU Go update. We kept the original integer reader.
- Dedicated one- and two-byte literal stores and a different branch for disjoint copies failed to show a repeatable overall improvement.
- A temporary file followed by a rename would change the behavior of existing links and files. The in-memory path retains the ordinary write behavior.
- Faster specialized paths still need to report the first decode error. If an optimization declines a patch after reading the source, we either retain the original bytes or rewind before retrying.
