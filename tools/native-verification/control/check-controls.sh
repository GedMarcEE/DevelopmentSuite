#!/usr/bin/env bash
set -euo pipefail

control_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
input=${1:?candidate client JAR required}
revision=${2:?candidate commit required}
graalvm=${3:?GraalVM installation required}
evidence=${4:?new evidence directory required}
mkdir -- "$evidence"
runner=(python3 -B "$control_dir/../run.py" --input "$input" --revision "$revision" --graalvm "$graalvm")

"${runner[@]}" "$control_dir/pair.json" --evidence "$evidence/positive"
jq -e '
  .status == "passed" and
  .stages.jvm_build.artifact.sha256 and
  .stages.image_build.artifact.sha256 and
  .stages.launch.exit_code == 0 and
  .stages.cleanup.workspace_removed
' "$evidence/positive/result.json"

scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
cp "$control_dir/build-jvm.sh" "$control_dir/PairControl.java" "$scratch/"
jq '.name = "wrong-pair-expectation" | .steps.launch.expected_output = "INTENTIONAL_FAILURE_MARKER"' \
    "$control_dir/pair.json" > "$scratch/negative.json"

if "${runner[@]}" "$scratch/negative.json" --evidence "$evidence/negative"; then
    echo 'The induced behavioral failure unexpectedly passed' >&2
    exit 1
fi
jq -e '
  .status == "failed" and
  .stages.jvm_build.status == "passed" and
  .stages.image_build.status == "passed" and
  .stages.launch.exit_code == 0 and
  .stages.launch.timed_out == false and
  .stages.launch.reason == "missing-output" and
  .stages.cleanup.workspace_removed
' "$evidence/negative/result.json"
