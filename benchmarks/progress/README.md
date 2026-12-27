# Compare Linux decoder builds

Use Python 3.11 or newer on Linux x86-64. The runner uses the existing matrix inputs and the pinned `build/v02/time-one` binary. Start at the repository root. Prepare the [matrix inputs](../matrix/README.md) and keep the original scalar executable in `build/verified/scalar`. Build R2 from commit `a2f4231` separately or extract its scalar executable from the original development archive into `build/v02/r2/verified/scalar`. The runner rejects either baseline if its bytes differ from the recorded hash. The current candidate lives under `build/v02/verified`. Set `BIN` to a frozen candidate and `SHA` to its predeclared SHA-256.

```bash
nice -n 15 ionice -c 3 taskset -c 6-8 python3 -B benchmarks/progress/run.py \
  --candidate "$BIN" --sha256 "$SHA" --cpus 6-8 --single 6 \
  --pages off allowed --rounds 5 --output build/progress-next
python3 -B benchmarks/progress/run.py --check build/progress-next --sha256 "$SHA"
```

The default run compares V1 scalar, R2 scalar, the candidate and Lotlab v3 on all 28 plain patches. The eight release pairs get a 2 GiB output limit on all three Rattle commands. Each process gets a fresh destination in /dev/shm. Use `--disk-dir DIR` for a separate series on an existing disk directory. Writes exclude fsync. Use a new results directory for each series.

- Add `--cases inputs/curl inputs/sqlite inputs/sqlite-zip inputs/make --affinity single --pages off` for a focused run. The two curl inputs have different names, `inputs/curl` and `pairs/curl`.
- `--cpus` checks the inherited mask. Normal runs use that mask and single runs use the selected member. A one-CPU mask defaults to single only. Allowed follows host policy and off disables THP for the process.
- The runner verifies warm source and patch residency before each launch. Every command gets a round-zero probe. The order rotates each round. Each output must match the target length and SHA-256. A failed command aborts the run.
- If set, `VCDIFF_LOAD_LOG` must end in the word `ok` and be less than ten seconds old. A `pause` reading or a sibling `paused` marker updated during the run invalidates the series. Discard incomplete results.

Retain `manifest.json`, `runs.jsonl.gz` and `complete`. The offline check needs the repository's published inventory and pins. It recomputes the schedule, verifies each record, and compares or recreates `summary.csv`. Pass `--csv PATH` to export a copy. Without `--sha256`, checking trusts the recorded candidate digest. File checksums detect accidental damage and do not authenticate who ran the benchmark.

The CSV excludes probes. It reports median wall time, nearest-rank p95, median user plus system CPU time, maximum peak RSS and median fault counts. Ratios divide each program's time by the candidate's time. Values above one favor the candidate. The paired ratio takes the median of same-round ratios. Candidate wins count strictly faster paired rounds.

For a disk smoke test and checker mutation tests, run `nice -n 15 ionice -c 3 taskset -c 2 python3 -B benchmarks/progress/test_progress.py`. It uses R2 as the stand-in candidate on `inputs/pairs` only.
