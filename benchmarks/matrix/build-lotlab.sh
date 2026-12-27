#!/usr/bin/env bash
# Build the original file adapter from an existing verified comparison kit.
# Pass a fresh output directory so the old host-native build is untouched.
set -euo pipefail
kit=$(realpath "$1")
out=$(realpath -m "$2")
test ! -e "$out/rust/bin/lotlab-v3"
mkdir -p "$out/rust/bin"
cd "$kit/rust"
printf '%s\n' \
 '0a564f43e1bf2d850bf3790b9ee5a7bcbdd6296a1c398b7f161439f290ab74cd  sources.sha256' \
 'e664e4ac5683920437a1f41e4ef664c32a9bc2c9f312cfa507caac8d7546feec  src/lotlab-rust/Cargo.lock' \
 '579c4c209ee407f6fa13148dde5a23c154e6be72bf94ee5cc2c73a3991056b59  src/lotlab-rust/Cargo.toml' \
 '6d625eaa4145e2ffef5b3cf46d51532ecde49f85f02ecd15993af01edb756ada  src/lotlab-rust/src/main.rs' |sha256sum -c -
grep '  upstream/lotlab/' sources.sha256 |sha256sum --quiet -c -
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/src" "$work/upstream"
cp -R src/lotlab-rust "$work/src/"
cp -R upstream/lotlab "$work/upstream/"
export CARGO_TARGET_DIR="$work/target" RUSTFLAGS="-C target-cpu=x86-64-v3 -C target-feature=+crt-static"
export CARGO_PROFILE_RELEASE_LTO=fat CARGO_PROFILE_RELEASE_CODEGEN_UNITS=1 CARGO_PROFILE_RELEASE_STRIP=true CARGO_PROFILE_RELEASE_PANIC=abort
nice -n 15 ionice -c 3 cargo build --offline --jobs 1 --locked --release --target x86_64-unknown-linux-gnu \
    --manifest-path "$work/src/lotlab-rust/Cargo.toml"
cp "$work/target/x86_64-unknown-linux-gnu/release/lotlab-rust" "$out/rust/bin/lotlab-v3"
ln -s "$kit/bin" "$out/bin"
ln -s "$kit/archives" "$out/archives"
sha256sum "$out/rust/bin/lotlab-v3"
