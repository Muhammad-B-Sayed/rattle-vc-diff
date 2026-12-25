# Decisions — rattle-vcdiff

| # | Decision | Reason |
|---|---|---|
| D1 | Pin `anthropics/rattle` release commit `3237c149` instead of tracking `openrattleorg/rattle` `main`. | Reproducible proof checking; Open Rattle fixes can be evaluated on a separate branch. |
| D2 | Split into small crates (`format`, `integers`, `addresses`, `instructions`, `decoder`, `cli`). | Ordinary Rattle builds reverify entire crates; small crates keep proof turnaround fast. |
| D3 | Strict RFC 3284 / `xdelta3` rejection of source→target cross-segment `COPY`. | Matches written RFC 3284 Section 5.3; explicitly documented against `open-vcdiff` divergence. |
| D4 | Zero-heap caller-provided output buffer `&mut [u8]` in v0 core decoder. | Eliminates heap OOM failure mode from the trusted base and makes bounds proofs direct. |
| D5 | Independent Python RFC 3284 oracle + `xdelta3`/`open-vcdiff` runner built before Rattle code. | Prevents the Rattle parser "specification gap" (proving a flawed spec). |
