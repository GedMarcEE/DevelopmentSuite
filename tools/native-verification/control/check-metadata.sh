#!/usr/bin/env bash
set -euo pipefail

control_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
input=${1:?candidate client JAR required}
revision=${2:?candidate commit required}
graalvm=${3:?GraalVM installation required}
evidence=${4:?new evidence directory required}
mkdir -- "$evidence"
runner=(python3 -B "$control_dir/../run.py" --input "$input" --revision "$revision" --graalvm "$graalvm")

scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
cp "$control_dir/MetadataControl.java" "$scratch/"
mkdir "$scratch/metadata"
jq --arg expected "MissingReflectionRegistrationError: Cannot reflectively access method 'com.guicedee.client.utils.Pair#getKey()'" '
  .name = "candidate-pair-metadata-missing" |
  .steps.launch.expected_exit = 172 |
  .steps.launch.expected_output = $expected
' "$control_dir/metadata.json" > "$scratch/missing.json"

"${runner[@]}" "$scratch/missing.json" --evidence "$evidence/missing"
"${runner[@]}" "$control_dir/metadata.json" --evidence "$evidence/restored"
