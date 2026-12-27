#!/usr/bin/env bash
# Recheck the mathematical definitions, proved programs and their file behavior.
set -euo pipefail
cd "$(dirname "$0")/.."

avx512=false
case "${1-}" in
  "") ;;
  --avx512) avx512=true ;;
  *) echo "Usage: $0 [--avx512]" >&2; exit 2 ;;
esac
if (( $# > 1 )); then echo "Usage: $0 [--avx512]" >&2; exit 2; fi

if "$avx512"; then
  for flag in avx512f avx512bw avx512cd avx512dq avx512vl avx512vbmi avx512_vbmi2 avx512_vnni avx512_vpopcntdq; do
    grep -qw -m 1 "$flag" /proc/cpuinfo || { echo "Missing CPU feature $flag" >&2; exit 1; }
  done
fi

refs=(--xdelta3 build/references/xdelta3 --open-vcdiff build/references/vcdiff)
oracle=(python3 oracle/run_diff.py --profile v02 --selftest --require-live "${refs[@]}")
export PYTHONDONTWRITEBYTECODE=1
mkdir -p build/v02/verified
scratch=$(mktemp -d build/verify_XXXXXXXX)
trap 'rm -r "$scratch"' EXIT

run_bazel() {
  local verb=$1
  shift
  nice -n 15 ionice -c 3 bazel --host_jvm_args=-XX:ActiveProcessorCount=2 \
    "$verb" --jobs=1 --local_resources=cpu=1 "$@"
}

check_cli() {
  local name=$1 binary="bazel-bin/cli/$2"
  cmp "$binary" "$binary.verdict"
  "${oracle[@]}" --candidate "$binary"
  python3 scripts/check-decoder.py "${refs[@]}" --candidate "$binary"
  python3 scripts/check-stream.py --candidate "$binary"
  python3 scripts/check-generated.py --candidate "$binary"
  python3 scripts/check-files.py --candidate "$binary"
  python3 scripts/check-dense.py --candidate "$binary"
  python3 scripts/check-dense-windows.py --candidate "$binary"
  python3 scripts/check-reuse.py --candidate "$binary"
  python3 scripts/check-extensions.py --candidate "$binary"
  python3 scripts/check-checked-windows.py --candidate "$binary"
  python3 scripts/check-read-ahead.py --candidate "$binary"
  python3 scripts/check-blocks.py --candidate "$binary"
  python3 scripts/check-bits.py --candidate "$binary"
  install -m 755 "$binary" "build/v02/verified/$name"
}

python3 -m unittest discover -s oracle
"${oracle[@]}"
python3 scripts/check-integers.py --spec integers/specs/Digits.antt
cases=$(python3 scripts/check-format-spec.py --generate-only "$scratch/cases")
run_bazel build "$cases" //integers/check:check //format/check:check \
  //checksum //checksum/fast //schedule //stripes //files/layout \
  //instructions //addresses //wide //bulk //plan //files //decoder //cli:rattle_vcdiff //cli:rattle_vcdiff_avx2
# Check the default target selection too. Exclude any disposable mutation packages.
run_bazel test --nocache_test_results -- //... -//build/...
python3 scripts/check-integers.py --candidate bazel-bin/integers/check/check
"${oracle[@]}" --candidate bazel-bin/format/check/check
check_cli scalar rattle_vcdiff
check_cli avx2 rattle_vcdiff_avx2

if "$avx512"; then
  run_bazel build --define=vcdiff=avx512 //cli:rattle_vcdiff_avx512
  run_bazel test --nocache_test_results --define=vcdiff=avx512 //bulk:bulk_test //decoder:decoder_test //checksum/fast:fast_test
  check_cli avx512 rattle_vcdiff_avx512
fi
