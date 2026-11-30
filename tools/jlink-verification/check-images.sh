#!/usr/bin/env bash
set -euo pipefail

linked_zip=$(realpath -- "${1:?fully linked ZIP required}")
external_zip=$(realpath -- "${2:?external module ZIP required}")
mkdir -- "${3:?new evidence directory required}"
evidence=$(realpath -- "$3")
scratch=$(mktemp -d)
cleanup() {
    local status=$?
    if rm -rf -- "$scratch" && [[ ! -e "$scratch" ]]; then
        printf 'Temporary images and launch directories removed. Exit status %s.\n' "$status" > "$evidence/cleanup.txt"
    else
        echo 'Temporary images could not be removed.' > "$evidence/cleanup.txt"
        status=1
    fi
    exit "$status"
}
trap cleanup EXIT

mkdir "$scratch/linked" "$scratch/external" "$scratch/launch" "$scratch/home"
unzip -q "$linked_zip" -d "$scratch/linked"
unzip -q "$external_zip" -d "$scratch/external"

{
    printf 'Run %s\n' "$(date -u +%Y%m%dT%H%M%SZ)"
    uname -srm
    sha256sum -- "$linked_zip" "$external_zip"
    for mode in linked external; do
        printf '\n%s release\n' "$mode"
        cat "$scratch/$mode/release"
        sha256sum -- "$scratch/$mode/lib/modules" "$scratch/$mode/bin/example"
    done
} > "$evidence/images.txt"

"$scratch/linked/bin/java" --list-modules > "$evidence/linked-modules.txt"
grep -Eq '^com\.guicedee\.examples\.inject\.basic(@|$)' "$evidence/linked-modules.txt"
test ! -d "$scratch/linked/modules"
"$scratch/external/bin/java" --list-modules > "$evidence/external-jdk-modules.txt"
if grep -q '^com\.guicedee\.examples\.vertx\.grpc' "$evidence/external-jdk-modules.txt"; then
    echo 'The external application unexpectedly appears in the linked JDK.' >&2
    exit 1
fi
"$scratch/external/bin/java" --module-path "$scratch/external/modules" --list-modules > "$evidence/external-app-modules.txt"
grep -Eq '^com\.guicedee\.examples\.vertx\.grpc(@| |$)' "$evidence/external-app-modules.txt"

grpc_port=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')
cd "$scratch/launch"
clean_env=(env -i PATH=/usr/bin:/bin "HOME=$scratch/home" LANG=C.UTF-8)
{
    printf '+ timeout 30s <extracted-linked-image>/bin/example\n'
    "${clean_env[@]}" timeout 30s "$scratch/linked/bin/example"
} > "$evidence/linked-launch.log" 2>&1
grep -Fxq 'Hello, World!' "$evidence/linked-launch.log"
grep -Fq 'Guiced injector is ready!' "$evidence/linked-launch.log"
grep -Fq 'Guice Context shutdown completed' "$evidence/linked-launch.log"
{
    printf '+ GRPC_EXAMPLE_HOST=127.0.0.1 GRPC_EXAMPLE_PORT=%s timeout 30s <extracted-external-image>/bin/example\n' "$grpc_port"
    "${clean_env[@]}" GRPC_EXAMPLE_HOST=127.0.0.1 GRPC_EXAMPLE_PORT="$grpc_port" \
        timeout 30s "$scratch/external/bin/example"
} > "$evidence/external-launch.log" 2>&1
grep -Fxq 'Hello, World!' "$evidence/external-launch.log"
grep -Fq "listening on 127.0.0.1:$grpc_port" "$evidence/external-launch.log"
grep -Fq 'Guice Context shutdown completed' "$evidence/external-launch.log"
python3 - "$grpc_port" <<'PYPORT'
import socket
import sys

with socket.socket() as client:
    client.settimeout(2)
    if client.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0:
        raise SystemExit("The gRPC listener survived application shutdown")
PYPORT

printf 'Both shipped launchers exited 0 and printed Hello, World!\n'
