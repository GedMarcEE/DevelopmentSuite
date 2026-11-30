#!/usr/bin/env bash
set -euo pipefail

tools_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo_dir=$(cd "$tools_dir/../.." && pwd)
candidate_dir=$(cd "${1:?candidate checkout required}" && pwd)
mkdir -p "${2:?evidence directory required}"
evidence_dir=$(cd "$2" && pwd)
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

graal_archive='graalvm-community-jdk-25i6-25.0.5.1_linux-x64_bin.tar.gz'
graal_sha256='d792848db26f1602f0a5cf2cd9279d9a652d32ab450d891ce616c9ca67e359d0'
mkdir "$scratch/graal" "$scratch/maven-home" "$scratch/repository"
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
    run curl --fail --silent --show-error --location --retry 3 \
        "https://github.com/graalvm/graalvm-ce-builds/releases/download/graal-25.6.5.1/$graal_archive" \
        --output "$scratch/$graal_archive"
    printf '%s  %s\n' "$graal_sha256" "$scratch/$graal_archive" | sha256sum --check
    run tar -xzf "$scratch/$graal_archive" --strip-components=1 -C "$scratch/graal"
    run java -version
    run javac -version
    run native-image --version
    run "$repo_dir/mvnw" --version
} 2>&1 | tee "$evidence_dir/toolchain.log"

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
