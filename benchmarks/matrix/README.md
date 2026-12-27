# Linux CLI evidence for 0.2

Use Python 3.11+, Linux x86-64, a C compiler, util-linux and the retained
comparison directory with `archives`, `bin` and `rust/bin`. Run at the project
root. The helper and runner never change machine policy. Use an idle host,
freeze the verified candidate before opening test results, and retain its
SHA-256, revision and complete build flags.

```bash
kit=$(echo ~/.local/state/rattle-vcdiff/comparison-*)
base=build/v02/compare
bash benchmarks/matrix/build-lotlab.sh "$kit" "$base"
mkdir -p build/v02
cc -O2 -Wall -Wextra benchmarks/time-one.c -o build/v02/time-one
python3 -B benchmarks/matrix/prepare.py --comparison "$base" --fetch
# Set BIN, SHA and BUILD to the frozen artifact, predeclared hash and build description.
run=(python3 -B benchmarks/matrix/run.py --root build/v02 --comparison "$base"
     --candidate "$BIN" --sha256 "$SHA" --build "$BUILD" --helper build/v02/time-one)
"${run[@]}" --output build/v02/warm
"${run[@]}" --cases pairs/go pairs/linux6 --cache cold --storage disk \
  --affinity normal --pages allowed --formats plain --output build/v02/cold
python3 -B benchmarks/check-report.py --v02 build/v02/{warm,cold} --csv build/v02/host.csv
```

The earlier Lotlab executable used instructions that the Intel test CPU
cannot run. Both development hosts now use the same x86-64-v3 binary with
Rust 1.101.0. The script checks the source and adapter digests first.
Rust embeds source paths in this executable. Rebuilding it under a different
path can change the digest. The retained report checker pins the original
binary. Record an independent build in a separate comparison with its own
pin and retain its build settings.

Pass `--cases inputs/pairs` to both preparation and measurement for a smoke
test. The default root uses the 20 `inputs/` directories and 8 `pairs/`
directories. The two curl pairs have different releases. Missing inputs are
rebuilt by the existing generators. Only `--fetch` authorizes fetching missing
release archives. Check free space for all expanded archives before starting.
Existing source, target and patch files must match the published digests.

- `plain` replays the original bytes. `checked` inserts the target window's
  big-endian Adler-32 into each delta and adjusts flags and lengths. The runner
  regenerates its hash independently of the retained checked patch.
- `xdelta` encodes a fresh patch with the pinned
  `xdelta3 -e -D -S none -s source target`, including metadata and checksums.
  Encoding can change the instructions. Use plain versus checked to isolate the
  cost on the same instruction stream.
- `allowed` and `off` set and read back PR_SET_THP_DISABLE in the timer before
  spawning each decoder. Allowed follows the host policy. It does not promise
  actual huge pages. Normal uses the inherited CPU mask, single pins all
  decoders to the same allowed CPU. Record any external affinity cap. Never
  label a restricted mask as all hardware threads.
- `disk` and `tmpfs` refer to output only. Defaults are the input root and
  /dev/shm. Change them with `--disk-dir` and `--tmpfs-dir`. Warm runs require
  all source and patch pages resident. Cold runs sync only those files, request
  POSIX_FADV_DONTNEED and require zero pages resident with mincore before each
  launch. This does not flush SSD or controller caches. Failed residency checks
  abort the shard. Add `--fsync` to a separate run for file synchronization
  after decoder exit. Its elapsed time is added to `with_sync_ms`. CPU time
  covers the decoder only. The containing directory is never synced.
- All programs get the same file bytes, CPU mask and page policy. Rattle gets
  a fixed 2 GiB limit on the eight release pairs, the default on the 20 cases.
  The runner checks every output SHA-256 after the timer ends. Round zero
  probes compatibility and warms each command. Failed references stay in the
  record without times. Candidate or measured failure aborts the shard. An
  optional VCDIFF_LOAD_LOG supports the same ok and paused convention as race.py.
- Five measured rounds by default rotate a deterministic initial order.
  `paired_median_ratio` is the median of rival time divided by Rattle time in
  the same round. `ratio_of_medians` divides the separate medians. A ratio
  above one favors Rattle. The p95 uses nearest rank. CPU is median user plus
  system per run. RSS is the largest wait4 high-water mark. Round -1 samples
  anonymous and private clean plus dirty KiB from smaps_rollup about every
  2 ms, outside the timing series. These sampled maxima can miss peaks. A blank
  field means no sample. They do not include sibling processes.

## Comparison scope

Pinned hpatchz 5.1.3 `-h` lists streaming, memory and checksum options, with
no thread-count switch. Both default and `-m` run with checksum policy intact.
Pinned xdelta3 3.3.0 and Open-VCDIFF 0.8.4 expose no thread-count switch in
their help. The retained Lotlab adapter takes exactly three paths and calls
`rxdelta::apply_paths` with default options. A normal mask permits parallelism
for every entrant. It does not force the same worker count. Google uses a
different checksum extension and can reject both checksum variants. This
roster provides no evidence for other binaries or the full historical field.

## Second host and evidence gate

On a second native Linux x86-64 host with a different CPU model, use the same
frozen executable, compatible ISA, reference binaries and input bytes. Copy or
regenerate the inputs, verify hashes, rebuild the small timer and repeat both
commands on local NVMe. Keep each host's manifest, runs and completion hashes
together. Split long jobs by cases or axes into disjoint directories. Use
fresh directories after interruptions. Do not merge runs from separate masks
or silently replace trials. Check all shards together.

```bash
python3 -B benchmarks/check-report.py --v02 host-a/{warm,cold} host-b/{warm,cold} \
  --strict --csv combined.csv
```

The checker rejects malformed or incomplete shards. Without strict mode it
also reports gaps on valid partial data. Strict mode requires both hosts, all
28 warm cases across three encodings, two page policies, two CPU settings and
two output filesystems, plus cold NVMe Go and Linux 6 runs on each host.
Synchronized runs are optional and separate. The gate checks coverage and
consistency. It certifies no speed claim or internal thread count.
