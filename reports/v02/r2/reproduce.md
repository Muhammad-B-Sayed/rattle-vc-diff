# Repeat the second candidate checks

Use the pinned Linux compiler and reference tools from the [build guide](../../../docs/build.md). These commands assume AVX-512 support. A v3-only machine can run the first two programs. The packaging script requires all three exact hashes.

```sh
./scripts/verify.sh --avx512
(cd build/v02/verified && sha256sum -c ../../../reports/v02/r2/builds.sha256)
python3 -B scripts/check-mutations-v02.py
python3 -B scripts/package-release.py
python3 -B scripts/check-v02-holdout.py --fetch --selftest
while read -r hash name; do
  bin="build/v02/verified/$name"
  python3 -B scripts/check-v02-holdout.py --candidate "$bin" --sha256 "$hash"
  python3 -B scripts/check-public-patches.py --candidate "$bin" --profile v02 \
    --project --translate --cache build/v02/public
  python3 -B scripts/check-large.py --gib 65 --candidate "$bin"
done < reports/v02/r2/builds.sha256
```

The 65 GiB tests pipe the result to a byte comparator. Do not use the file-writing option on a memory-backed filesystem. To check the download layout, unpack the archive in a new directory, check its SHA256SUMS and run the following from the checkout with BIN_DIR set to the extracted bin directory.

```sh
python3 -B scripts/check-release.py "$BIN_DIR" --profile v02 --avx512
```

[Random seeds](checks/random.txt) are listed in chunks of 2,048. Repeat one chunk with `python3 -B scripts/check-random.py --bin-dir build/v02/verified --seed FIRST --cases 2048`, adding `--checked` after the checked seed line. Plain and checked runs use different seeds.

## Measurements

Follow [matrix preparation](../../../benchmarks/matrix/README.md) for the comparison binaries and input files. The published program hashes identify the exact binaries used here. Use the [short-test adapters](../../../benchmarks/short/README.md) to repeat the two 200-round series. The release checks take substantial temporary space. Run one at a time.

```sh
python3 -B scripts/check-matrix-files.py --variants scalar avx2 avx512 --formats plain checked xdelta
python3 -B reports/v02/recheck.py
```

R2 used logical CPUs 6, 7 and 8, with single-CPU trials on CPU 6. Each process inherited nice 15 and idle I/O priority. Several CPU-limited correctness checks ran on separate CPUs while collecting timings. These are low-priority desktop measurements. They include the effects of clock speed changes and disk activity. Each benchmark shard records the mask and page policy in its manifest.

| Inputs | Encodings | Storage for output | CPU modes | Page policies | Timed rounds | Programs |
|---|---|---|---|---|---:|---|
| 20 small inputs | Plain | Btrfs, tmpfs | Both | Both | 5 | Rattle and Lotlab |
| 20 small inputs | Checksums added | tmpfs | Three CPUs | Both | 5 | Rattle, Lotlab, xdelta3, hpatchz |
| Eight releases | Plain | tmpfs | Both | Both | 3 | Rattle and Lotlab |
| Go and Linux 6, cold | Plain | Btrfs | Three CPUs | Allowed | 3 | Rattle and Lotlab |

Both modes allow each program to use the entire assigned mask. The page policies allow or disable transparent huge pages for the child processes. Neither changes system settings. The cold test synchronizes only its own source and patch, requests their eviction and then checks residency. It excludes an output fsync. The benchmark [runner](../../../benchmarks/matrix/run.py) fails on missing or incomplete data.

The [full coverage gate](../../../benchmarks/matrix/report.py) also asks for a larger competitor roster, all encodings on all axes and cold data on two distinct Linux hosts. Read [the coverage log](evidence/cli-coverage.txt) before using any speed claim.
