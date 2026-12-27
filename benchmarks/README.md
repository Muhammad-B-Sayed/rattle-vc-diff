# Compare file decoders

See the [0.2 Linux matrix](matrix/README.md) for the two-host CLI procedure and evidence checks. See [library measurements](library/README.md) for the decode-only procedure.

Run from the repository root on Linux with Python 3.9 or newer. Build the
candidates and pinned `build/references/{xdelta3,vcdiff}` tools beforehand.
The script uses those exact reference paths and assumes they match `UPSTREAM.lock`.

```sh
python3 benchmarks/compare.py --sized --kib 1024 --warm 5 \
  --candidate scalar=build/verified/scalar --candidate avx2=build/verified/avx2
```

Repeat `--candidate NAME=PATH` for each optimized build. Each executable gets
`SOURCE PATCH OUTPUT` and must write the full target and exit zero. The driver
removes the old output before each run and checks every byte afterward. It
stops on failure or a 60-second timeout. It never substitutes another decoder.
The fallback count covers the driver only.

With `--sized`, the driver passes the exact output size as the fourth argument
to each candidate. This avoids timing repeated decoding as the output grows.
Leave it off to time the default CLI behavior. Both reference programs always
use their own buffer policies. Add `--candidate avx512=build/verified/avx512`
after running the AVX-512 verification on a compatible machine.

The default base size is 1024 KiB. Use `--kib` for 4 to 8192 KiB. The first patch
adds seven bytes and repeats them with one overlapping target COPY. The second
uses pinned xdelta3 to encode a seeded binary image with a variable-length edit
per 4 KiB page. Both expected targets come directly from the generator.

Each row times one program at a time, including process startup and file I/O.
Patch generation and byte checks are outside the timer. The first run for each
case and program is separate. Caches stay intact, so the first run may already
benefit from cached data. The next `--warm` runs, 20 by default, use fresh
processes. The table reports their median and nearest-rank p95 in milliseconds.
Peak RSS is the largest Linux `wait4` reading across all runs in the row.
It can include Python's memory footprint before exec, so treat it as an upper
bound. Small decoders may all show the same value.

## Reproduce the file comparison

Use Python 3.11 or later for `race.py`. The Rust adapter calls library entry points and never substitutes a decoder. It uses the published versions in [Cargo.lock](rust/Cargo.lock). Build the standalone Rust executable from the repository root with one Cargo job. The measured version used Rust 1.101.0, the native CPU, static linking, one code generation unit and full link-time optimization.

```bash
# From the project root after scripts/verify.sh
RUSTFLAGS="-C target-cpu=native -C target-feature=+crt-static" \
  nice -n 15 ionice -c 3 cargo build --manifest-path benchmarks/rust/Cargo.toml \
  --locked --release --jobs 1 --target x86_64-unknown-linux-gnu
nice -n 15 ionice -c 3 python3 -B benchmarks/race.py --programs benchmarks/duel.json \
  --seed 89110 --rounds 20 --output build/race1
nice -n 15 ionice -c 3 python3 -B benchmarks/race.py --programs benchmarks/duel.json \
  --seed 89111 --rounds 20 --output build/race2 --cases large mixed partial overlap fixed edits small
python3 -B benchmarks/summarize.py build/race1 build/race2
```

Use a fresh output directory for each run. [duel.json](duel.json) contains portable commands for the three original Rust libraries and two pinned references. Add other executables using the same argument format. The names in the [results](../reports/performance.md) separate file and memory modes. The comparison includes process launch, input reads and output writes. It excludes encoding, validation of returned bytes and disk synchronization. Linux `wait4` can inherit the launcher's memory high-water mark, so the recorded RSS is only an upper bound.

The default seven cases match the earlier Rust comparison byte for byte. For each command the runner checks one untimed output first. An error, a timeout or a byte mismatch excludes that command for that case. For the remaining programs, it shuffles the order each round, discards one warm-up per series and validates every timed output. A failure during timing stops the series. If using the optional `VCDIFF_LOAD_LOG`, record a fresh line ending in ` ok` at least every 10 seconds and touch an adjacent `paused` marker whenever a timing is interrupted.

### Extra inputs

Use the official archives below. The runner checks the SHA-256 of each archive before reading its contents. It never executes or installs the downloaded software.

```bash
mkdir -p build/archives
for v in 3490100 3500400; do
  curl -fsSL "https://www.sqlite.org/2025/sqlite-amalgamation-$v.zip" -o "build/archives/$v.zip"
done
for v in 4.4 4.4.1; do
  curl -fsSL "https://ftp.gnu.org/gnu/make/make-$v.tar.gz" -o "build/archives/make-$v.tar.gz"
done
```

For the full set of inputs append `--archive-dir build/archives` and use these case lists in the two commands above.

```text
--cases small edits fixed overlap partial mixed large scatter history literal dense sqlite sqlite-zip pairs interior scatter-back make
--cases make scatter-back interior pairs sqlite-zip sqlite dense literal history scatter large mixed partial overlap fixed edits small
```

For comparable storage, use an idle Linux machine with a RAM-backed temporary directory. Keep the same storage and settings across programs. The reported tests used `GOMAXPROCS=2` and `DOTNET_PROCESSOR_COUNT=2`. The portable configuration runs a subset of the programs. The [input list](../reports/inputs.csv) records the size and hash of every source, patch and expected answer.

### Expanded comparison and resource check

The [expanded report](../reports/expanded/README.md) adds three fresh updates. Download the two [jq releases](https://github.com/jqlang/jq/releases), [curl sources](https://curl.se/download/) and [GNU Make 4.3](https://ftp.gnu.org/gnu/make/make-4.3.tar.gz) into the same archive directory as above. The runner verifies the input hashes. It only uses jq as binary data.

```bash
for v in 1.7.1 1.8.0; do
  curl -fsSL "https://github.com/jqlang/jq/releases/download/jq-$v/jq-linux-amd64" -o "build/archives/jq-$v"
done
for v in 8.10.1 8.11.0; do
  curl -fsSL "https://curl.se/download/curl-$v.tar.gz" -o "build/archives/curl-$v.tar.gz"
done
curl -fsSL https://ftp.gnu.org/gnu/make/make-4.3.tar.gz -o build/archives/make-4.3.tar.gz
```

Use the same runner and use a JSON command map for the desired programs. The 20-case run uses seeds 95320 and 95321 with the two lists below. Both series use 20 rounds. The [program manifest](../reports/expanded/programs.csv) includes command arguments and executable hashes. The [survey](../reports/expanded/releases.md) identifies the six new Rust builds and embedded decoders.

```text
--cases small edits fixed overlap partial mixed large scatter history literal dense sqlite sqlite-zip pairs interior scatter-back make make-old jq curl
--cases curl jq make-old make scatter-back interior pairs sqlite-zip sqlite dense literal history scatter large mixed partial overlap fixed edits small
```

For the GNU Make resource check, create a JSON map containing only programs that passed this input. The example below uses the two published Rust comparators and this project's executable from the portable command map. The recorded focused run also included Lotlab, HDiffPatch memory mode, Oxidelta memory mode and our prior executable.

```bash
cc -O2 -Wall -Wextra -o build/time-one benchmarks/time-one.c
python3 -c 'import json; d=json.load(open("benchmarks/duel.json")); print(json.dumps({k:d[k] for k in ("rattle","xdelta-rs","oxidelta")}))' > build/make-programs.json
run_make_check() {
  nice -n 15 ionice -c 3 python3 -B benchmarks/make-check.py --programs build/make-programs.json \
    --archive-dir build/archives --helper build/time-one "$@"
}
run_make_check --work-dir /tmp --rounds 40 --output build/ram.csv
run_make_check --work-dir build --rounds 25 --output build/disk.csv
run_make_check --work-dir build --evict --rounds 20 --output build/evict.csv
```

The C wrapper starts a fresh process and calls `wait4` so the parent's Python memory does not dominate peak RSS. CPU time adds user and kernel time for all decoder threads. Each warm run alternates randomly between normal affinity and one allowed CPU. The eviction run requests `POSIX_FADV_DONTNEED` on the two test inputs only. This is advisory. It cannot guarantee a cold drive. None of the timers include output verification or a durability flush.

## December 26 memory and single-CPU tests

Use the release inputs above, Python 3.11 or newer, and the same Linux commands for each competing implementation. [Programs](../reports/public/programs.csv) lists the exact executable hashes and arguments. The `before` entry is the preceding verified scalar build. Put the commands in a JSON object using the same placeholders as [duel.json](duel.json). Use the two case lists above in opposite orders with seeds 13321 and 13322. For the broad comparison use 10 measured rounds per series. For the single-CPU comparison use 20 rounds per series with just `rattle`, `before` and `lotlab-rust`. Prefix that command with `taskset -c 0` on a machine that makes CPU 0 available. Each program starts fresh. Compare the resulting `inputs.csv` files as sets of rows before combining opposite orders.

The focused tests use a separate C timer and shuffle programs within each round. You can set the paths below to a prepared command map and local copies of the release archives.

```bash
cc -O2 -Wall -Wextra benchmarks/time-one.c -o build/time-one
run_focused_check() {
  nice -n 15 ionice -c 3 python3 -B benchmarks/make-check.py \
    --archive-dir build/archives --helper build/time-one "$@"
}
run_focused_check --programs build/three.json --case curl --rounds 36 \
  --work-dir /tmp --output build/curl-warm.csv
nice -n 15 ionice -c 3 python3 -B benchmarks/no-huge-pages.py \
  python3 -B benchmarks/make-check.py --archive-dir build/archives --helper build/time-one \
  --programs build/three.json --case curl --rounds 16 --work-dir /tmp --output build/curl-ordinary.csv
```

Repeat with `--case make`, and with a disk-backed working directory and new output filenames. The second command turns off transparent huge pages for that process and its children. It changes no machine setting. The separate `--plan-control` option adds one empty previous-target window before the real patch. That operation asks Rattle to use the ordinary decoder immediately. This input is for measuring wasted preparation in the previous build only. Keep it out of comparisons with other tools.

The [memory experiment](pages/src/main.rt) makes a copy of the release **source** file through two buffers. It does no VCDIFF decoding. Build the checked target with `bazel build //benchmarks/pages`, then use `--pages bazel-bin/benchmarks/pages/pages` in place of `--programs`. The flat mode reads the file into a fresh vector. Zeroed, reserved and padded compare nearly 2 MiB chunks. Grown reserves a single large buffer using the two-step allocation. The [operation counter](pages/spans.py) accepts the uncompressed patches as arguments and reads the pinned xdelta3 instruction listing. It assumes a dictionary starting at file offset zero and fresh output for each window.

## Eight release updates

Add `--keep-pairs build/release-inputs` to the [public corpus command](../reports/public/README.md). This retains the eight checked source and target pairs and patches, requiring about 10 GiB more disk space. The [timing script](releases.py) checks the recorded input hashes before timing and compares every result to the original file. The same 2 GiB limit applies to every Rattle run. Use `{capacity}` only for a separate test with the exact output size supplied.

Build the C timer above and put the Lotlab executable at `build/lotlab-rust`. The original test used a memory-backed `/tmp` for output. Each invocation starts the same random sequence and saves all six rounds to a new file.

```bash
results=$(mktemp -d build/updates.XXXXXXXX)
cat > "$results/programs.json" <<'JSON'
{
  "rattle": ["build/verified/scalar", "{source}", "{patch}", "{output}", "2147483648"],
  "lotlab-rust": ["build/lotlab-rust", "{source}", "{patch}", "{output}"],
  "xdelta3": ["build/references/xdelta3", "-d", "-q", "-D", "-R", "-s", "{source}", "{patch}", "{output}"]
}
JSON
for pair in curl ffmpeg postgresql go tensorflow gcc linux5 linux6; do
  nice -n 15 ionice -c 3 python3 -B benchmarks/releases.py \
    --pairs build/release-inputs --inventory reports/public/corpora.csv \
    --programs "$results/programs.json" --helper build/time-one \
    --work-dir /tmp --cases "$pair" --seed 18044 --rounds 5 \
    --output "$results/$pair.csv" || break
done
```

Exclude round 0 when calculating medians. Compare the [individual timings](../reports/public/release-runs.csv) and [summary](../reports/public/release-times.csv).

## Independent windows

The [follow-up run](../reports/updates/README.md) used the same inputs and timer. The [program list](../reports/updates/programs.csv) records each argument list and binary digest. For the eight updates extend the command map above before running the loop.

```bash
python3 - "$results/programs.json" <<'PY'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
commands = json.loads(path.read_text())
commands["open-vcdiff"] = ["build/references/vcdiff", "decode",
    "--max_target_file_size=2147483648", "--dictionary={source}",
    "--delta={patch}", "--target={output}"]
path.write_text(json.dumps(commands, indent=2))
PY
```

For the extra Linux 6 runs, keep only Rattle and Lotlab, then add `before` with the same arguments as Rattle and the previous executable. Use seed 23901 and `--cases linux6`. Run 11 measured rounds with `taskset -c 0` and a further five under [no-huge-pages.py](no-huge-pages.py) with normal affinity. Keep these results separate.

For the 20 main tests, use the two orders above with the commands in the `normal` group. Repeat with `taskset -c 0` using the `pinned` group. Use seeds 70221 and 70222 in that order and 10 measured rounds per series. For each case, take the median of the 20 measured times for each program. Divide the other program's median by Rattle's. Report the geometric mean of those ratios so each case counts once. The separate Linux 6 tests do not enter either average.

## Dense updates

The [dense update measurements](../reports/dense/README.md) use the same commands as the independent-window run with the following changes.

- Verify the current Linux executables against [builds.sha256](../reports/dense/builds.sha256) and compare command lines against [programs.csv](../reports/dense/programs.csv). The `before` entry now points to the [preceding scalar build](../reports/updates/builds.sha256).
- Use seeds 81221 and 81222 for the normal and pinned 20-case passes. Keep 10 measured rounds per pass, omit round 0 of each pass, and compare input hashes with [the original inventory](../reports/expanded/inputs.csv).
- Use the same eight release commands and seed 18044. The separate 11-round single-CPU and five-round ordinary-page controls now use `--cases go` with seed 23901.
- For the larger field, use [these commands](../reports/dense/broad-programs.csv) with `race.py`, five timed rounds each. Split the 20 inputs in inventory order into four batches of five. Use 49101, 49106, 49111 and 49116 as the seeds. A failed initial byte comparison or failed command has no timing. Do not count failures as wins.
- The separate Go screen shuffles those 24 commands once with Python seed 45138. Add a 2 GiB limit for Rattle and Google as in the release comparison. Use a fresh process with a 25-second timeout and check every successful output with `cmp`. This is a screening pass only.
- For the extra Go release, use the original Go target as the new source and the official [Go 1.19.4 Linux amd64 archive](https://go.dev/dl/go1.19.4.linux-amd64.tar.gz) as the next version. Decompress the gzip wrapper only. Use the xdelta3 options in [check-corpora.py](../scripts/check-corpora.py) and compare with [these hashes](../reports/dense/holdout.sha256). Use the same C timer with Rattle, Lotlab and the prior Rattle build in that initial order, shuffling per round with seed 61100. Omit the first warm-up and take the median of seven runs.

## Release candidate 1

Run `python3 benchmarks/check-report.py` to recalculate the main ratios from the recorded times without a Rattle checkout. The [checker](check-report.py) rejects missing or duplicate rounds, invalid elapsed times, broken order columns, inconsistent summary numbers and timings for failed commands. The previous Rattle build is excluded from the fastest rival on each row. The input inventories, one-off screen and extra Go runs are listed separately in the [report](../reports/rc1/README.md).

Run the [dense update procedure](#dense-updates) with the [release candidate binaries](../reports/rc1/builds.sha256), the [recorded commands](../reports/rc1/programs.csv) and the [previous build](../reports/dense/builds.sha256) as `before`. Use the same seeds and case order. In particular, run each large update separately so the shuffle starts from seed 18044 for each case. Wait for stable load first. If a pause interrupts a round on a large update, repeat that whole round with its original order and omit the interrupted data. All other interrupted batches are discarded and restarted.

The additional [ROM Weaver, slap and XDeltaSharp run](../reports/rc1/other-programs.csv) uses seeds 30811, 30816, 30821 and 30826 in four batches of five cases. Use five measured rounds per case. For the separate three-round Go run, use seed 54091. Follow the same command conventions as the [preceding run](../reports/dense/README.md#additional-file-tools), with the 2 GiB output limit for Rattle on the large Go update.

We selected the Go 1.19.4 to 1.19.5 update after freezing the binaries. Use the [official Go archives](https://go.dev/dl/) for Linux amd64. Check the [1.19.4 archive](../reports/rc1/holdout.sha256) and [1.19.5 archive](../reports/rc1/go195.sha256) hashes. Decompress each gzip stream to a tar file and apply the same xdelta3 encoder flags. Compare the source, patch and expected target with the recorded digests. For the regular and CPU 0 checks, start with the four release commands in the order Rattle, Lotlab, xdelta3, Open-VCDIFF. Shuffle a fresh copy of that list for every round with a single Python random generator seeded with 47831 per check. Exclude round 0 and take the median of rounds 1 through 7. A fresh process executes each command, followed by an untimed complete byte comparison.
