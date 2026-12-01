#!/usr/bin/env bash
set -euo pipefail

tools_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo_dir=$(cd "$tools_dir/../.." && pwd)
candidate_dir=$(cd "${1:?candidate checkout required}" && pwd)
mkdir -p "${2:?evidence directory required}"
evidence_dir=$(cd "$2" && pwd)
export_client=${3:-}
if [[ -n "$export_client" && "$export_client" != --export-client ]]; then
    printf 'Unknown option: %s\n' "$export_client" >&2
    exit 2
fi
expected_commit=$(<"$tools_dir/candidate.txt")
actual_commit=$(git -C "$candidate_dir" rev-parse HEAD)

if [[ "$actual_commit" != "$expected_commit" ]]; then
    printf 'Expected candidate %s, found %s\n' "$expected_commit" "$actual_commit" >&2
    exit 1
fi
if [[ -n $(git -C "$candidate_dir" status --porcelain --untracked-files=no --ignore-submodules=untracked) ]]; then
    echo 'Candidate checkout contains changes to tracked files or submodule revisions.' >&2
    exit 1
fi
if [[ $(uname -s -m) != 'Linux x86_64' ]]; then
    echo 'The toolchain smoke run requires Linux x86_64.' >&2
    exit 1
fi

scratch=$(mktemp -d)
cleanup() {
    local status=$?
    if rm -rf -- "$scratch" && [[ ! -e "$scratch" ]]; then
        printf 'Temporary Maven repository and build files removed. Exit status %s.\n' "$status" > "$evidence_dir/cleanup.txt"
    else
        echo 'Temporary build files could not be removed.' > "$evidence_dir/cleanup.txt"
        status=1
    fi
    exit "$status"
}
trap cleanup EXIT

run() {
    printf '+ '
    printf '%q ' "$@"
    printf '\n'
    "$@"
}

mkdir "$scratch/maven-home" "$scratch/repository"
export JAVA_HOME="$scratch/graal"
export PATH="$JAVA_HOME/bin:$PATH"
export MAVEN_USER_HOME="$scratch/maven-home"
export MAVEN_SKIP_RC=1
unset MAVEN_OPTS MAVEN_ARGS MVNW_REPOURL MVNW_USERNAME MVNW_PASSWORD JAVA_TOOL_OPTIONS JDK_JAVA_OPTIONS _JAVA_OPTIONS
run_url="${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-GuicedEE/DevelopmentSuite}/actions/runs/${GITHUB_RUN_ID:-}"
{
    printf 'Candidate %s\n' "$actual_commit"
    printf 'Tooling checkout %s\n' "$(git -C "$repo_dir" rev-parse HEAD)"
    if [[ -n ${GITHUB_RUN_ID:-} ]]; then
        printf 'Run %s (attempt %s)\n' "$run_url" "${GITHUB_RUN_ATTEMPT:-1}"
    else
        printf 'Local run %s\n' "$(date -u +%Y%m%dT%H%M%SZ)"
    fi
    printf 'Hosted runner %s %s\n' "${ImageOS:-local}" "${ImageVersion:-}"
    run uname -srm
    run cat /etc/os-release
    run git --version
    run gcc --version
    run ld --version
    run ldd --version
    if command -v dpkg-query >/dev/null; then
        run dpkg-query -W gcc binutils libc6-dev zlib1g-dev
    fi
    run "$tools_dir/install-graal.sh" "$JAVA_HOME"
    run java -version
    run javac -version
    run native-image --version
} 2>&1 | tee "$evidence_dir/toolchain.log"

if ! run "$repo_dir/mvnw" --version 2>&1 | tee -a "$evidence_dir/toolchain.log"; then
    # The wrapper still verifies the pinned checksum when using the alternate Central host.
    export MVNW_REPOURL=https://repo1.maven.org/maven2
    printf 'Retry the Maven distribution from %s.\n' "$MVNW_REPOURL" | tee -a "$evidence_dir/toolchain.log"
    run "$repo_dir/mvnw" --version 2>&1 | tee -a "$evidence_dir/toolchain.log"
fi

git -C "$candidate_dir" submodule status --recursive > "$evidence_dir/submodules.txt"
if grep -qE '^[-+U]' "$evidence_dir/submodules.txt"; then
    echo 'Initialize the candidate submodules recursively at the recorded gitlinks.' >&2
    exit 1
fi

# Link zlib with the same compiler used by Native Image before resolving project dependencies.
printf '#include <zlib.h>\nint main(void) { return zlibVersion()[0] == 0; }\n' > "$scratch/link-probe.c"
{
    run gcc "$scratch/link-probe.c" -lz -o "$scratch/link-probe"
    run "$scratch/link-probe"
    run ldd "$scratch/link-probe"
    run sha256sum "$scratch/link-probe"
} 2>&1 | tee "$evidence_dir/link-probe.log"

maven=("$repo_dir/mvnw" -B -ntp -s "$tools_dir/central-settings.xml" -is "$tools_dir/central-settings.xml"
       "-Dmaven.repo.local=$scratch/repository" -Dmaven.test.skip=true -Dmaven.javadoc.skip=true
       -Dgpg.skip=true -Dspotless.skip=true)
profiles='?guicedee-boms,?jwebmp-boms,?guicedee,?services,?entityassist,?jwebmp,?activity-master'
products='GuicedEE/client,JWebMP/core,EntityAssist/EntityAssist,ActivityMaster/bom,ActivityMaster/client'
cd "$candidate_dir"
run "${maven[@]}" -f GuicedEE/services/Maven/flatten-maven-plugin/pom.xml clean install \
    2>&1 | tee "$evidence_dir/bootstrap.log"
run "${maven[@]}" -Pguicedee-boms,jwebmp-boms clean install \
    2>&1 | tee "$evidence_dir/boms.log"
run "${maven[@]}" "-P$profiles" -pl "$products" -am -T 4 clean install \
    2>&1 | tee "$evidence_dir/candidate-build.log"

cp -R "$tools_dir/smoke" "$scratch/smoke"
cd "$scratch/smoke"
run "${maven[@]}" package dependency:tree dependency:copy-dependencies \
    -Dscope=runtime -DincludeScope=runtime "-DoutputFile=$evidence_dir/runtime-dependencies.txt" \
    "-DoutputDirectory=$scratch/smoke/lib" 2>&1 | tee "$evidence_dir/smoke-build.log"
run jar --describe-module --file target/candidate-smoke-1.jar > "$evidence_dir/jar-description.txt"
sha256sum target/candidate-smoke-1.jar lib/*.jar > "$evidence_dir/sha256.txt"
cp target/candidate-smoke-1.jar "$evidence_dir/"
run timeout 30s java -cp 'target/candidate-smoke-1.jar:lib/*' net.guiced.smoke.CandidateSmoke \
    2>&1 | tee "$evidence_dir/launch.log"
grep -Fxq 'CANDIDATE_SMOKE_OK Guiced JWebMP EntityAssist ActivityMaster' "$evidence_dir/launch.log"

if [[ "$export_client" == --export-client ]]; then
    client_jars=(lib/client-*.jar)
    if [[ ${#client_jars[@]} != 1 || ! -f ${client_jars[0]} ]]; then
        echo 'Expected exactly one Guiced client JAR in the candidate dependencies.' >&2
        exit 1
    fi
    cp "${client_jars[0]}" "$evidence_dir/guiced-client.jar"
    python3 -B "$repo_dir/tools/native-verification/inventory.py" lib/*.jar \
        > "$scratch/native-metadata-inventory.json"
    mv "$scratch/native-metadata-inventory.json" "$evidence_dir/"
fi
