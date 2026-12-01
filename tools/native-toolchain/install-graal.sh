#!/usr/bin/env bash
set -euo pipefail

destination=${1:?new GraalVM directory required}
archive='graalvm-community-jdk-25i6-25.0.5.1_linux-x64_bin.tar.gz'
checksum='d792848db26f1602f0a5cf2cd9279d9a652d32ab450d891ce616c9ca67e359d0'
release='https://github.com/graalvm/graalvm-ce-builds/releases/download/graal-25.6.5.1'
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

curl --fail --silent --show-error --location --retry 3 "$release/$archive" --output "$scratch/$archive"
printf '%s  %s\n' "$checksum" "$scratch/$archive" | sha256sum --check
mkdir -- "$destination"
tar -xzf "$scratch/$archive" --strip-components=1 -C "$destination"
