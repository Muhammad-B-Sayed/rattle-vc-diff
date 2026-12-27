# Decode-only measurements

Each executable reads SOURCE, PATCH and EXPECTED once per process. It measures
one library call at a time on a monotonic clock, then checks the exact length and
bytes after each call. It writes the last result to OUTPUT. The Python runner
independently checks that file against the published SHA-256. A measured
process makes one excluded warm-up call, followed by COUNT minus one calls.
The output from the adapter is one integer nanosecond value per call.

## Reproduce

Use the [CLI matrix](../matrix/README.md) inputs and comparison directory.
The build needs Linux x86-64, the project Rattle checkout, Bazel, Python with
tarfile's data filter, CMake, C/C++ compilers, and Rust 2024 with dependencies
already in the local Cargo cache. Run from the project root. The build uses
one job. No system package installation or reference executable fallback
occurs. Omit both `--avx512` flags on a machine without the project's v4 ISA.

```bash
base=$(echo ~/.local/state/rattle-vcdiff/comparison-*)
python3 -B benchmarks/library/build.py --comparison "$base" --fetch --avx512 \
  --output build/v02/library-bin
python3 -B benchmarks/matrix/prepare.py --comparison "$base" --fetch
python3 -B benchmarks/library/run.py --bin build/v02/library-bin --avx512 \
  --rounds 5 --iterations 3 --output build/v02/library-run
python3 -B benchmarks/library/run.py --check build/v02/library-run \
  --output build/v02/recomputed.csv
cmp build/v02/library-run/summary.csv build/v02/recomputed.csv
```

An existing Bazel wrapper may be passed with `--bzl PATH`. The build checks
each Rattle binary against its verdict and saves both before changing ISA.
It compiles pinned C/C++ sources in a temporary directory. The first
`--fetch` fills `build/v02/library-cache` with SHA-256 checked downloads.
Pass `--cache DIR` for a different cache. Subsequent builds work offline
without `--fetch`. The Rust build uses a copy of the verified Lotlab sources
and the committed Cargo lock with `--locked --offline`. Its relative
dependency path is valid inside that temporary workspace.

For a short functional check add `--cases inputs/pairs` to prepare and run,
and use `--rounds 1 --iterations 1`. Use `--formats plain checked` to compare
identical instruction streams, or include `xdelta` to measure freshly encoded
patches with application headers. Use `--cpu N` to choose an allowed logical
CPU. Otherwise the first allowed CPU runs every adapter. To measure ordinary
pages run the collector through `python3 benchmarks/no-huge-pages.py python3
-B benchmarks/library/run.py ...`. The manifest records the inherited process
policy. Keep every output directory separate. Freeze all binary hashes before
a measured series.

### Optional Zig adapter

Pass `--zig /path/to/zig` to the build and `--zaza` to the runner to include
Zaza at revision `2eaf4803f8515cc79ef0551278d9ba076d48e758`. The build verifies
the source digest, uses Zig 0.16.0 ReleaseFast and retains the original 64 MiB
output ceiling. The adapter frees the result with the same allocator after
the timed call. Larger outputs are excluded when the upstream decoder rejects
them. The C++ adapter uses the same executable for the four C/C++ modes.

The C, C++, Rust and Zig library builds target x86-64-v3, as do the
default Linux Rattle executables. The AVX-512 result uses a different
processor target and appears separately.

## What the clock includes

- Rattle calls the proved scalar, AVX2 or AVX-512 entry point with a reusable
  mutable output slice. There is no FFI. The build verifies the entry point
  and its dependencies. The clock and file operations use the usual
  unconfined IO boundary. Timing accuracy is an experimental property.
- xdelta3 3.3.0 uses xd3_decode_memory with the same output capacity.
  Google Open-VCDIFF 0.8.4 creates a fresh streaming decoder and decodes
  the whole patch into a reserved string. Both use the project source pins.
- HDiffPatch 0696136 calls vcpatch_with_cache on memory streams with
  verification enabled and an 8 MiB reusable scratch area. Its VCDIFF API
  exposes no thread count. The build omits the separate HDiff worker runtime.
- Lotlab dbb73e3 uses rxdelta::apply with default checksum verification and a
  reserved output vector. Oxidelta 0.1.4 uses its fast decode_all API.
  RetroArch 69d9362 uses vcdiff_decode. The latter two allocate their returned
  output as part of the API call. Their final output release is outside the
  clock. With the Zig option, Zaza also allocates inside the timed call.

Input reads, caller buffer reservation and prefill, equality tests and output
writes are outside the clock. Internal allocations and copies stay inside.
The expected target and inputs stay resident in the process. Large cases
can use several GiB. Run them serially on an idle machine. Do not combine
these numbers with file timings or treat them as CLI memory measurements.

The runner tests a single-bit checksum corruption after each successful
checked compatibility probe. Rejection of a valid patch or acceptance of a
bad checksum excludes that adapter on that input. No time or speed ratio
is credited. A Rattle failure, crash, timeout, output mismatch or failure
after admission stops the run. The raw JSONL includes the probe and each
process in deterministic rotating order. The summary takes the median of
each process's measured nanoseconds, then the median across processes.
GB/s uses decimal target bytes per nanosecond. The paired ratio is the
median of each process median divided by scalar's median in that round.
