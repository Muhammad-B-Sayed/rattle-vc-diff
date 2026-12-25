#!/usr/bin/env bash
set -euo pipefail

# Bootstraps Anthropic's pinned Rattle commit into ../_toolchains/rattle
# Requires: x86-64 Linux w/ AVX2, >=32 GiB RAM, gcc, rustup, bazelisk (as `bazel`).
# Note: Initial full bootstrap takes ~4-6 hours. Run solo without other heavy builds.

PINNED_COMMIT="3237c1496bb7566637d2bacf51c67d8c984d4e56"
TOOLCHAIN_DIR="$(cd "$(dirname "$0")/../.." && pwd)/_toolchains/rattle"

echo "==> Checking host prerequisites"
grep -q -m 1 avx2 /proc/cpuinfo || { echo "ERROR: AVX2 CPU required"; exit 1; }
for cmd in git gcc rustup bazel; do
  command -v "$cmd" >/dev/null || { echo "ERROR: missing required tool: $cmd"; exit 1; }
done

mkdir -p "$(dirname "$TOOLCHAIN_DIR")"
if [ ! -d "$TOOLCHAIN_DIR/.git" ]; then
  echo "==> Cloning anthropics/rattle into $TOOLCHAIN_DIR"
  git clone https://github.com/anthropics/rattle.git "$TOOLCHAIN_DIR"
fi

cd "$TOOLCHAIN_DIR"
git fetch origin "$PINNED_COMMIT" || true
git checkout "$PINNED_COMMIT"

echo "==> Ensuring x86_64-unknown-linux-musl target is installed for AnTT"
(cd antt && rustup target add x86_64-unknown-linux-musl)

if [ ! -x "$TOOLCHAIN_DIR/rattle/build/rattle" ]; then
  echo "==> Starting Rattle bootstrap (4-6 hours; quiet periods of ~1 hour are normal)"
  (cd rattle && ./bootstrap.sh)
else
  echo "==> Found existing $TOOLCHAIN_DIR/rattle/build/rattle — skipping bootstrap"
fi

echo "==> Verifying official cat example"
(cd rattle && echo hello | bazel run //tests/programs/cat)
echo "==> Done! You can now run bazel inside rattle-vcdiff."
