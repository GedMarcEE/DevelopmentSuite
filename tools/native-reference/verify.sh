#!/usr/bin/env bash
set -euo pipefail

tools_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
suite_tools=$(cd "$tools_dir/../.." && pwd)
candidate=$(cd "${1:?Specify a disposable frozen DevelopmentSuite checkout}" && pwd)
mkdir -p "${2:?Specify an evidence directory}"
evidence=$(cd "$2" && pwd)
scope_examples=
if [[ -n ${3:-} ]]; then
    scope_examples=$(cd "$3" && pwd)
fi
examples="$candidate/GuicedEE/examples"
mode=${4:-reference}
case "$mode" in
    reference) ;;
    shared)
        [[ -n $scope_examples ]] || { echo "Shared verification needs an Examples checkout." >&2; exit 1; }
        provider=$(cd "${5:?Specify the Vert.x provider checkout for shared verification}" && pwd)
        [[ -z $(git -C "$provider" status --porcelain --untracked-files=no) ]] || { echo "Provider checkout has tracked edits." >&2; exit 1; }
        ;;
    *) echo "Unknown verification mode: $mode" >&2; exit 1 ;;
esac

expected_candidate=$(<"$suite_tools/tools/native-toolchain/candidate.txt")
expected_examples=$(git -C "$candidate" rev-parse HEAD:GuicedEE/examples)
if [[ $(git -C "$candidate" rev-parse HEAD) != "$expected_candidate" ||
      $(git -C "$examples" rev-parse HEAD) != "$expected_examples" ]]; then
    echo "Expected DevelopmentSuite $expected_candidate and Guiced Examples $expected_examples." >&2
    exit 1
fi
if [[ -n $(git -C "$candidate" status --porcelain --untracked-files=no --ignore-submodules=untracked) ]]; then
    echo 'Candidate checkout contains edits to tracked inputs.' >&2
    exit 1
fi
if [[ -n $scope_examples &&
      -n $(git -C "$scope_examples" status --porcelain --untracked-files=no) ]]; then
    echo 'Scope example checkout contains edits to tracked inputs.' >&2
    exit 1
fi
git -C "$candidate" submodule status --recursive > "$evidence/submodules.txt"
if grep -qE '^[-+U]' "$evidence/submodules.txt"; then
    echo 'Initialize all candidate submodules at the recorded revisions.' >&2
    exit 1
fi
if [[ $(uname -s -m) != 'Linux x86_64' ]]; then
    echo 'This reference run uses Linux x86-64.' >&2
    exit 1
fi

scratch=$(mktemp -d)
cleanup() {
    local status=$?
    if rm -rf -- "$scratch" && [[ ! -e $scratch ]]; then
        printf 'Temporary build cache removed. Exit status %s.\n' "$status" > "$evidence/cleanup.txt"
    else
        echo 'Temporary build cache could not be removed.' > "$evidence/cleanup.txt"
        status=1
    fi
    exit "$status"
}
trap cleanup EXIT

export JAVA_HOME="${JAVA_HOME:?Set JAVA_HOME to the pinned GraalVM Community JDK}"
export PATH="$JAVA_HOME/bin:$PATH"
export MAVEN_USER_HOME="$scratch/maven-home"
export NATIVE_IMAGE_USER_HOME="$scratch/native-image"
export NATIVE_IMAGE_OPTIONS='--parallelism=4 -J-Xmx10g'
export MAVEN_SKIP_RC=1
unset MAVEN_OPTS MAVEN_ARGS MVNW_REPOURL MVNW_USERNAME MVNW_PASSWORD JAVA_TOOL_OPTIONS JDK_JAVA_OPTIONS _JAVA_OPTIONS
mkdir "$scratch/repository"

log_run() {
    local log="$evidence/$1"
    shift
    printf 'Writing %s\n' "$log"
    {
        printf 'Working directory: %s\n+ ' "$PWD"
        printf '%q ' "$@"
        printf '\n'
        "$@"
    } > "$log" 2>&1
}

{
    printf 'Run: %s\n' "${GITHUB_RUN_ID:-$(date -u +%Y%m%dT%H%M%SZ)}"
    printf 'DevelopmentSuite: %s\nGuiced Examples: %s\n' "$expected_candidate" "$expected_examples"
    if [[ -n $scope_examples ]]; then
        printf 'Guiced Examples scope control: %s\n' "$(git -C "$scope_examples" rev-parse HEAD)"
    fi
    printf 'Native Image options: %s\n' "$NATIVE_IMAGE_OPTIONS"
    uname -srm
    java -version
    native-image --version
    gcc --version
    ld --version
    "$suite_tools/mvnw" --version
} > "$evidence/inputs.log" 2>&1
grep -Fq 'GraalVM CE 25.6.5.1+2.1' "$evidence/inputs.log"
grep -Fq 'Apache Maven 4.0.0-rc-7' "$evidence/inputs.log"

maven=("$suite_tools/mvnw" -B -ntp -s "$suite_tools/tools/native-toolchain/central-settings.xml"
       -is "$suite_tools/tools/native-toolchain/central-settings.xml" "-Dmaven.repo.local=$scratch/repository")
build=(-Dmaven.test.skip=true -Dmaven.javadoc.skip=true -Dgpg.skip=true)
profiles='?guicedee-boms,?guicedee,?services,?guicedee-native'
cd "$candidate"
log_run bootstrap.log "${maven[@]}" "${build[@]}" -f GuicedEE/services/Maven/flatten-maven-plugin/pom.xml clean install
log_run boms.log "${maven[@]}" "${build[@]}" -Pguicedee-boms clean install
log_run candidate.log "${maven[@]}" "${build[@]}" "-P$profiles" -pl GuicedEE/native-image,GuicedEE/rest -am -T 4 clean install
log_run jvm-regression.log "${maven[@]}" "-P$profiles" -pl GuicedEE/services/Google/guice-core,GuicedEE/native-image \
    -Dtest=JvmCompatibilityTest,AheadOfTimeEnhancerTest,LocalScopeTest -Dsurefire.failIfNoSpecifiedTests=false test
for suite in JvmCompatibilityTest AheadOfTimeEnhancerTest LocalScopeTest; do
    grep -Eq "Tests run: [1-9][0-9]*, Failures: 0, Errors: 0, Skipped: 0, .*\.${suite}$" "$evidence/jvm-regression.log"
done

if [[ $mode == shared ]]; then
    git -C "$provider" rev-parse HEAD > "$evidence/vertx-revision.txt"
    log_run vertx-provider.log "${maven[@]}" -Dgpg.skip=true -Dmaven.javadoc.skip=true -f "$provider/pom.xml" clean install
    mkdir "$scratch/bin"
    export PREFLIGHT_MVNW="$suite_tools/mvnw"
    export PREFLIGHT_SETTINGS="$suite_tools/tools/native-toolchain/central-settings.xml"
    export PREFLIGHT_REPO="$scratch/repository"
    cat > "$scratch/bin/mvn" <<'WRAPPER'
#!/bin/sh
exec "$PREFLIGHT_MVNW" -s "$PREFLIGHT_SETTINGS" -is "$PREFLIGHT_SETTINGS" "-Dmaven.repo.local=$PREFLIGHT_REPO" "$@"
WRAPPER
    chmod +x "$scratch/bin/mvn"
    export PATH="$scratch/bin:$PATH"
    cd "$scope_examples"
    log_run inventory.log python3 -B tools/native-image/check-inventory.py
    for family in Inject Rest; do
        target="$family/NativeImage"
        mkdir "$evidence/$family"
        log_run "$family/build.log" python3 -B tools/native-image/build.py "$target" \
            --inputs-file "$evidence/$family/inputs.json" --native-option=--verbose \
            --native-option=--exact-reachability-metadata=com.guicedee.examples
        tar -C "$target/target/native-image" -czf "$evidence/$family/linux-x86_64.tar.gz" .
        (cd "$evidence/$family" && sha256sum linux-x86_64.tar.gz > sha256.txt)
    done
    log_run runtime.log python3 -B "$tools_dir/verify-runtime.py" "$scope_examples" "$evidence" --shared-builder
    cat "$evidence/runtime.log"
    exit 0
fi

cd "$examples"
log_run reference-build.log "${maven[@]}" "${build[@]}" -Pnative -pl Inject/NativeImage,Rest/NativeImage -am clean package
grep -Fq 'Guiced native: 1 metadata providers, 1 intercepted classes prepared' "$evidence/reference-build.log"
grep -Fq 'Guiced native: 1 metadata providers, 0 intercepted classes prepared' "$evidence/reference-build.log"

runtime=(python3 -B "$tools_dir/verify-runtime.py" "$examples" "$evidence")
if [[ -n $scope_examples ]]; then
    cd "$scope_examples"
    log_run scope-build.log "${maven[@]}" "${build[@]}" -Pnative -pl Inject/NativeImage -am clean package
    grep -Fq 'Guiced native: 1 metadata providers, 1 intercepted classes prepared' "$evidence/scope-build.log"
    runtime+=(--scope-examples "$scope_examples")
fi
log_run runtime.log "${runtime[@]}"
cat "$evidence/runtime.log"
