#!/usr/bin/env python3
"""Verify the native Persistence/Basic example inside tools/native-fixtures' postgres fixture."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    executable = args.executable.resolve(strict=True)
    args.evidence.mkdir(parents=True, exist_ok=True)
    if os.environ.get("FIXTURE_KIND") != "postgres":
        parser.error("launch this verifier with the postgres fixture")
    fixture_id = os.environ["FIXTURE_ID"]
    with executable.open("rb") as binary:
        checksum = hashlib.file_digest(binary, "sha256").hexdigest()
    log = args.evidence / "persistence.log"
    with tempfile.TemporaryDirectory() as scratch, log.open("w") as stream:
        env = {key: os.environ[key] for key in ("DB_URL", "DB_USER", "DB_PASSWORD")}
        env.update(HOME=scratch, PATH="/usr/bin:/bin", LANG="C.UTF-8", HTTP_PORT="0",
                   HTTP_HOST="127.0.0.1", HTTPS_ENABLED="false", TELEMETRY_ENABLED="false",
                   LOG4J_SHUTDOWN_HOOK_ENABLED="false")
        with subprocess.Popen([str(executable)], cwd=scratch, env=env, stdin=subprocess.DEVNULL,
                              stdout=stream, stderr=subprocess.STDOUT) as proc:
            try:
                deadline = time.monotonic() + 60
                while "User created successfully" not in log.read_text():
                    if proc.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError(f"Persistence insert did not complete. See {log}")
                    time.sleep(0.1)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                try:
                    status = proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    raise RuntimeError(f"Persistence process did not shut down. See {log}")
    if status not in (0, 143, -15) or "Guice Context shutdown completed" not in log.read_text():
        raise RuntimeError(f"Persistence shutdown failed. See {log}")
    query = "select name, email from users order by id"
    result = subprocess.check_output([
        "docker", "exec", f"guiced-native-postgres-{fixture_id}", "psql", "-XAt",
        "-v", "ON_ERROR_STOP=1", "-U", os.environ["DB_USER"], "-d", os.environ["FIXTURE_DATABASE"],
        "-c", query,
    ], text=True, timeout=10).strip()
    if result != "John Doe|john@example.com":
        raise RuntimeError(f"Unexpected committed row: {result!r}")
    receipt = {"command": [str(executable)], "sha256": checksum, "fixture_id": fixture_id,
               "shutdown_exit": status, "shutdown_completed": True, "query": query, "result": result}
    (args.evidence / "persistence.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()
