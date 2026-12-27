# Decisions — rattle-vcdiff

| # | Decision | Reason |
|---|---|---|
| D1 | Pin `anthropics/rattle` release commit `3237c149` instead of tracking `openrattleorg/rattle` `main`. | Reproducible proof checking; Open Rattle fixes can be evaluated on a separate branch. |
| D2 | Split the work across `format`, `integers`, `addresses`, `instructions`, `wide`, `bulk`, `decoder` and `cli`. | Rattle rechecks whole crates. A change to a block proof can leave the reference and scalar operations alone. |
| D3 | Strict RFC 3284 / `xdelta3` rejection of source→target cross-segment `COPY`. | Matches written RFC 3284 Section 5.3; explicitly documented against `open-vcdiff` divergence. |
| D4 | Zero-heap caller-provided output buffer `&mut [u8]` in v0 core decoder. | Eliminates heap OOM failure mode from the trusted base and makes bounds proofs direct. |
| D5 | Independent Python RFC 3284 oracle + `xdelta3`/`open-vcdiff` runner built before Rattle code. | Prevents the Rattle parser "specification gap" (proving a flawed spec). |
| D6 | Check window capacity after partitioning the delta and before executing any operation. | A malformed layout has its own error. A later instruction failure cannot override an earlier shortage of space. |
| D7 | Share the window and instruction loops. Vary only the target copy method. | All three entry points prove the same contract. The scalar path also handles short tails. |
| D8 | Select the AVX-512 processor at build time. | A verified machine-code routine can require a specific CPU. A separate target avoids running it on a default machine. |
| D9 | Default the file tool to 64 MiB of output and accept a byte limit. | Bound expansion by default while letting callers with a known size decode in one pass up to 64 MiB. The library always uses the supplied slice. |
| D10 | Keep `MODULE.bazel.lock` with the project. | Record the resolved Bazel dependencies, including the platform rules used to select the AVX-512 build. The separate `UPSTREAM.lock` pins Rattle and the external decoders. |
| D11 | Prove the planned output against the same bounded reference for any source of a given length. | The patch determines every source range. A partial update can skip most of the file. A separate safety clause covers ranges that total list operations could silently shorten. |
| D12 | Keep planning, optional caches and file writes outside the allocation-free core. | Limit the plan by instruction bytes and window count. Large inserts stay borrowed. Dense operations can go straight to the memory decoder. |
| D13 | Use portable block doubling for long scalar copies and recognize literal runs. | An overlapping copy may need its own newly written bytes. The proofs preserve that order and the untouched tail without extra padding. |
| D14 | Prepare bounded output space during large fallback reads, and use up to two helpers for large file transfers. | Time spent waiting on Linux page allocation dominated the Make update. Thread refusal falls back to serial work. CPU and elapsed time need separate measurements. |
| D15 | Store only marked stripes for sparse backward references. | A small backward reference should not require touching every page in the window. Compaction preserves the entire seed of an overlapping copy. |
