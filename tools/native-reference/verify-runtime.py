#!/usr/bin/env python3
"""Check the frozen candidate's Inject and REST executables from a fresh directory."""

import argparse
import hashlib
import http.client
import json
import re
import signal
import socket
import subprocess
import tempfile
import time
from pathlib import Path


STARTUP = "[PostStartup] Guiced injector is ready!"
INTERCEPTED = "[intercepted] Hello, World!"
SHUTDOWN = "Guice Context shutdown completed"
SCAN_ERROR = "runtime classpath scanning is unavailable"
SINGLETON = "[scope] Greeter singleton reused"
LISTENER = re.compile(r"Server \d+/\d+ started successfully on port (\d+)")
CLEANUP = re.compile(r"Pre-destroy services execution completed - Success: \d+, Failed: 0")


def runtime_environment(workspace, discovery="spi"):
    return {
        "HOME": str(workspace),
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "GUICEDEE_DISCOVERY_MODE": discovery,
        "GUICEDEE_STARTUP_TIMEOUT_SECONDS": "20",
        "GUICEDEE_FAILED_STARTUP_CLEANUP_SECONDS": "5",
    }


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run_inject(executable, evidence, discovery="spi", scoped=False, explicit_property=False):
    name = "inject-scope" if scoped else f"inject-{discovery}"
    log = evidence / f"{name}.log"
    with tempfile.TemporaryDirectory(prefix=f"{name}-") as scratch, log.open("w") as stream:
        env = runtime_environment(scratch, discovery)
        command = [str(executable)]
        if explicit_property:
            command.append("-DGUICEDEE_DISCOVERY_MODE=scan")
        result = subprocess.run(
            command, cwd=scratch, env=env, stdout=stream, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, timeout=30, check=False,
        )
    output = log.read_text(encoding="utf-8")
    if discovery == "scan":
        require(result.returncode == 1, f"Expected scan rejection with exit 1. See {log}")
        require(SCAN_ERROR in output and STARTUP not in output, f"Expected the scan diagnostic. See {log}")
    else:
        require(result.returncode == 0, f"Expected successful Inject exit. See {log}")
        require(STARTUP in output and INTERCEPTED in output, f"Expected startup and interception. See {log}")
        if scoped:
            require(SINGLETON in output, f"Expected singleton identity assertion. See {log}")
    require(SHUTDOWN in output and CLEANUP.search(output), f"Expected completed Guice shutdown. See {log}")
    return {"command": command, "environment": env, "exit": result.returncode,
            "shutdown_completed": True, "log": log.name}


def wait_for_listener(process, log):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        match = LISTENER.search(log.read_text(encoding="utf-8", errors="replace"))
        if match:
            return int(match[1])
        if process.poll() is not None:
            break
        time.sleep(0.1)
    raise RuntimeError(f"REST did not report a loopback listener. See {log}")


def run_rest(executable, evidence, exact=False):
    log = evidence / "rest-spi.log"
    with tempfile.TemporaryDirectory(prefix="rest-spi-") as scratch, log.open("w") as stream:
        env = runtime_environment(scratch)
        env.update(HTTP_ENABLED="true", HTTP_HOST="127.0.0.1", HTTP_PORT="0",
                   HTTPS_ENABLED="false", TELEMETRY_ENABLED="false",
                   LOG4J_SHUTDOWN_HOOK_ENABLED="false")
        command = [str(executable)]
        if exact:
            command.append("-XX:MissingRegistrationReportingMode=Exit")
        with subprocess.Popen(
            command, cwd=scratch, env=env, stdout=stream, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        ) as process:
            try:
                port = wait_for_listener(process, log)
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                try:
                    connection.request("GET", "/hello/World")
                    response = connection.getresponse()
                    body = response.read().decode("utf-8")
                    require(response.status == 200 and body == "Hello, World!",
                            f"Unexpected REST response {response.status} {body!r}. See {log}")
                    if exact:
                        connection.request("GET", "/nonexistent-native-example")
                        missing = connection.getresponse()
                        missing.read()
                        require(missing.status == 404, f"Unexpected missing-route response. See {log}")
                finally:
                    connection.close()
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    exit_code = process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise RuntimeError(f"REST did not stop after SIGTERM. See {log}")

    output = log.read_text(encoding="utf-8")
    require("Creating Guice injector" in output, f"Expected runtime injector creation. See {log}")
    require(exit_code in {0, 128 + signal.SIGTERM} and SHUTDOWN in output and CLEANUP.search(output),
            f"Expected REST to stop cleanly after SIGTERM. See {log}")
    with socket.socket() as probe:
        probe.settimeout(1)
        require(probe.connect_ex(("127.0.0.1", port)) != 0, f"REST port {port} is still reachable")
    return {"command": command, "environment": env,
            "actual_http_port": port, "request": "GET /hello/World", "http_status": response.status,
            "body": body, "signal": "SIGTERM", "exit": exit_code, "shutdown_completed": True,
            "listener_closed": True, "log": log.name, **({"missing_route_status": missing.status} if exact else {})}


def digest(path):
    with path.open("rb") as stream:
        hash_object = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hash_object.update(chunk)
        return hash_object.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("examples", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--scope-examples", type=Path)
    parser.add_argument("--shared-builder", action="store_true", help="use target/native-image outputs")
    args = parser.parse_args()
    args.evidence.mkdir(parents=True, exist_ok=True)
    output = Path("target/native-image" if args.shared_builder else "target")
    inject = (args.examples / "Inject/NativeImage" / output / "inject-native-example").resolve()
    rest = (args.examples / "Rest/NativeImage" / output / "rest-native-example").resolve()
    cases = [
        ("inject-spi", inject, lambda: run_inject(inject, args.evidence)),
        ("inject-scan", inject, lambda: run_inject(inject, args.evidence, discovery="scan",
                                                  explicit_property=args.shared_builder)),
        ("rest-spi", rest, lambda: run_rest(rest, args.evidence, exact=args.shared_builder)),
    ]
    if args.scope_examples:
        scoped = (args.scope_examples / "Inject/NativeImage/target/inject-native-example").resolve()
        cases.append(("inject-scope", scoped, lambda: run_inject(scoped, args.evidence, scoped=True)))

    results = {}
    for name, executable, run in cases:
        results[name] = {"sha256": digest(executable), **run()}
        print(f"{name}: verified ({results[name]['sha256']})", flush=True)
    (args.evidence / "runtime-results.json").write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8",
    )


if __name__ == "__main__":
    main()
