#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
backend="$root/GuicedEE/website-backend"
jlink_project="$root/GuicedEE/website-backend-jlink"
maven_args=(-B -ntp -U -DskipTests)
if [[ -n ${MAVEN_LOCAL_REPOSITORY:-} ]]; then
  maven_args+=("-Dmaven.repo.local=$MAVEN_LOCAL_REPOSITORY")
fi

echo "=== [1/2] building website-backend jar ==="
mvn "${maven_args[@]}" "$@" -f "$backend/pom.xml" install

echo "=== [2/2] building website-backend-jlink (Linux runtime) ==="
mvn "${maven_args[@]}" "$@" -f "$jlink_project/pom.xml" install

echo "=== JLINK_DONE ==="
"$jlink_project/target/maven-jlink/default/bin/java" --validate-modules

