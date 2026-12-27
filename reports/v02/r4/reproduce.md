# Repeat the Linux R4 checks

Commit `2359872` builds the original development archive. The same commands at tag `v0.2.0` produce the [release archive](../release/README.md) with matching executable hashes and updated packaging.

Use a Linux x86-64 host and the [pinned toolchain](../../../docs/build.md). AVX-512 verification needs a processor with all the extensions listed there. Run from the repository root. The 65 GiB check streams bytes through a comparator and needs no 65 GiB output file.

```bash
./scripts/verify.sh --avx512
(cd build/v02/verified && sha256sum -c ../../../reports/v02/r4/builds.sha256)
python3 -B scripts/check-mutations-v02.py
python3 -B scripts/package-release.py
python3 -B scripts/check-v02-holdout.py --fetch --selftest
while read -r sha program; do
    bin=build/v02/verified/$program
    python3 -B scripts/check-blocks.py --candidate "$bin"
    python3 -B scripts/check-public-patches.py --project --translate --profile v02 \
        --candidate "$bin" --cache build/v02/public
    python3 -B scripts/check-v02-holdout.py --candidate "$bin" --sha256 "$sha"
    python3 -B scripts/check-large.py --candidate "$bin" --gib 65
done < reports/v02/r4/builds.sha256
```

Run the [boundary tests](../../../scripts/check-files.py) and [dense-window tests](../../../scripts/check-dense-windows.py) with at least eight available CPUs for the extra parallel cases. Both take `--candidate PATH`. For the [random checks](checks/random.txt), run `python3 -B scripts/check-random.py --bin-dir build/v02/verified --cases 2048 --seed FIRST` for each recorded interval. Add `--checked` for intervals below the checked seed line.

Extract the archive into an empty directory. Verify SHA256SUMS there. From the source checkout, run `python3 -B scripts/check-release.py "$BIN_DIR" --profile v02 --avx512` with BIN_DIR pointing at its extracted bin directory.

## Speed comparisons

Prepare the files with the [matrix instructions](../../../benchmarks/matrix/README.md). Run `python3 -B scripts/check-matrix-files.py --variants scalar avx2 avx512 --formats plain checked xdelta` to compare every output to its pinned reference. See [the comparison runner](../../../benchmarks/progress/README.md) for the location of each earlier executable. Check V1 against [the original hashes](../../rc1/builds.sha256) and R2 against [its own hashes](../r2/builds.sha256).

The Intel checks ran in Ubuntu on Windows 11 using WSL2. Logical CPUs 0 through 2 were available and CPU 0 handled the single-CPU trials. To repeat the Intel run, use `--cases` with the 20 names under `inputs/` and omit the release pairs. The disk comparison on AMD uses those same smaller inputs with `--disk-dir build/v02`.

The following commands assume logical CPUs 6, 7 and 8 are available. Change those numbers on other hosts. Keep each trial directory separate. For the recorded AMD run, the smaller inputs, the five medium releases, GCC, Linux 5 and Linux 6 used separate directories with the same settings.

```bash
BIN=build/v02/verified/scalar
SHA=$(awk '$2 == "scalar" { print $1 }' reports/v02/r4/builds.sha256)
nice -n 15 ionice -c 3 taskset -c 6-8 python3 -B benchmarks/progress/run.py \
    --candidate "$BIN" --sha256 "$SHA" --cpus 6-8 --single 6 --pages off allowed \
    --rounds 4 --output build/v02/paired
python3 -B benchmarks/progress/run.py --check build/v02/paired --sha256 "$SHA"
```

The [separate file runner](../../../benchmarks/matrix/run.py) covers checksums and cold storage. Give it the same executable, digest, CPU mask and priorities as above. For warm checksummed updates, select the 20 inputs, both page policies, normal affinity, tmpfs output and five rounds against Lotlab, xdelta3 and hpatchz. For cold updates select Go and Linux 6, plain patches, normal affinity, large pages allowed, disk output and three rounds against Lotlab. Neither test includes an output fsync.

## External checks

The Intel measurements came from the Windows 11 host in a disposable Ubuntu WSL2 environment. The 41 file checks on that host used the first test set for this same R4 executable. Run the current file tests to include the four later dense-window cases. The AMD results include all 45.

The [package hash](package.sha256) covers the Linux development archive. The [build hashes](builds.sha256) apply to the executables before and after extraction. The timing records pin the default scalar executable. Both earlier versions also use their default scalar programs. A fast machine can take several minutes for the release-pair timing runs because the runner hashes every result.
