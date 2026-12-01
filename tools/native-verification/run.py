#!/usr/bin/env python3
"""Run one bounded Linux native verification scenario and retain its evidence."""

import argparse
import hashlib
import json
import os
import platform
import re
import shlex
import signal
import subprocess
import tempfile
import time
from pathlib import Path


REQUIRED_STAGES = ("jvm_build", "image_build", "launch")
STAGES = ("toolchain", *REQUIRED_STAGES, "cleanup")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
URL_CREDENTIALS = re.compile(r"(?<=://)[^/\s@]+@")
MAX_LOG_BYTES = 8 * 1024 * 1024


def complete_plan(plan):
    if not isinstance(plan, dict) or not isinstance(plan.get("name"), str) or not plan["name"]:
        raise ValueError("Scenario requires a name")
    steps = plan.get("steps")
    if not isinstance(steps, dict) or (set(steps) - {*REQUIRED_STAGES, "cleanup"}):
        raise ValueError("Scenario requires a steps object with valid stage names")
    for stage in (*REQUIRED_STAGES, "cleanup"):
        if stage == "cleanup" and stage not in steps:
            continue
        step = steps.get(stage)
        if not isinstance(step, dict):
            raise ValueError(f"Missing {stage} stage")
        argv = step.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(arg, str) and arg for arg in argv):
            raise ValueError(f"{stage} requires a nonempty argv")
        seconds = step.get("timeout_seconds")
        if type(seconds) is not int or not 1 <= seconds <= 1800:
            raise ValueError(f"{stage} requires a timeout between 1 and 1800 seconds")
        exit_code = step.get("expected_exit", 0)
        if type(exit_code) is not int or not 0 <= exit_code <= 255:
            raise ValueError(f"{stage} has an invalid expected exit code")
        output = step.get("expected_output")
        if stage == "launch" or output is not None:
            if not isinstance(output, str) or not output:
                raise ValueError(f"{stage} requires nonempty expected_output")
        artifact = step.get("artifact")
        if stage in {"jvm_build", "image_build"} or "artifact" in step:
            if (not isinstance(artifact, str) or not artifact or Path(artifact).is_absolute()
                    or ".." in Path(artifact).parts):
                raise ValueError(f"{stage} requires an artifact path inside the workspace")
    return steps


def sha256(path):
    with path.open("rb") as artifact:
        return hashlib.file_digest(artifact, "sha256").hexdigest()


def redact(value, secrets):
    for secret in secrets:
        value = value.replace(secret, "[REDACTED]")
    return URL_CREDENTIALS.sub("[REDACTED]@", value)


def kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def execute(stage, step, workspace, evidence, env, secrets):
    argv = step["argv"]
    check = step.get("expected_output")
    expected_exit = step.get("expected_exit", 0)
    timeout_seconds = step["timeout_seconds"]
    log_path = evidence / f"{stage}.log"
    start = time.monotonic()
    result = {
        "command": redact(shlex.join(argv), secrets), "log": log_path.name,
        "timeout_seconds": timeout_seconds, "expected_exit": expected_exit, "exit_code": None,
        "timed_out": False, "status": "failed",
    }
    with tempfile.TemporaryFile(dir=workspace) as raw:
        try:
            with subprocess.Popen(
                argv, cwd=workspace, env=env, stdout=raw, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, start_new_session=True,
            ) as process:
                try:
                    process.wait(timeout=timeout_seconds)
                except subprocess.TimeoutExpired:
                    result["timed_out"] = True
                finally:
                    kill_group(process)
                    result["exit_code"] = process.wait()
        except OSError as error:
            raw.write(f"{error}\n".encode())
        raw.seek(0)
        data = raw.read(MAX_LOG_BYTES + 1)
    truncated = len(data) > MAX_LOG_BYTES
    output = data.decode("utf-8", errors="replace")
    with log_path.open("w", encoding="utf-8") as log:
        log.write(redact(output, secrets))
        if truncated:
            log.write("\n[Output exceeded the evidence size limit]\n")
    result["elapsed_seconds"] = round(time.monotonic() - start, 3)
    if result["timed_out"]:
        result["reason"] = "timeout"
    elif result["exit_code"] != expected_exit:
        result["reason"] = "unexpected-exit"
    elif truncated:
        result["reason"] = "log-limit"
    elif check is not None and check not in output:
        result["reason"] = "missing-output"
    elif "artifact" in step:
        artifact = (workspace / step["artifact"]).resolve()
        if not artifact.is_relative_to(workspace) or not artifact.is_file():
            result["reason"] = "missing-artifact"
        else:
            result["artifact"] = {"path": step["artifact"], "sha256": sha256(artifact)}
    if "reason" not in result:
        result["status"] = "passed"
    if check is not None:
        result["expected_output"] = redact(check, secrets)
    return result


def environment(args, workspace, scenario_dir):
    home = workspace / "home"
    home.mkdir()
    env = {
        "PATH": f"{args.graalvm / 'bin'}:{os.defpath}", "JAVA_HOME": str(args.graalvm),
        "HOME": str(home), "TMPDIR": str(workspace), "LANG": "C.UTF-8",
        "NATIVE_SCENARIO_DIR": str(scenario_dir), "NATIVE_INPUT": str(args.input),
        "NATIVE_CANDIDATE_REVISION": args.revision,
    }
    for name in args.env:
        if not ENV_NAME.fullmatch(name) or name in env or name not in os.environ:
            raise ValueError(f"Cannot forward environment variable {name}")
        env[name] = os.environ[name]
    secrets = sorted({env[name] for name in args.env if env[name]}, key=len, reverse=True)
    return env, secrets


def verify(args, plan, steps):
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    record = {
        "scenario": plan["name"], "candidate_revision": args.revision,
        "input": {"name": args.input.name, "sha256": sha256(args.input)},
        "platform": {"os": platform.system(), "architecture": platform.machine()},
        "started_utc": started, "run_id": os.environ.get("GITHUB_RUN_ID") or started,
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "stages": {stage: {"status": "skipped"} for stage in STAGES},
    }
    results = record["stages"]
    workspace = None
    try:
        with tempfile.TemporaryDirectory(prefix="native-verification-") as directory:
            workspace = Path(directory).resolve()
            env, secrets = environment(args, workspace, args.scenario.parent)
            try:
                results["toolchain"] = execute(
                    "toolchain", {"argv": ["native-image", "--version"], "timeout_seconds": 15},
                    workspace, args.evidence, env, secrets,
                )
                if results["toolchain"]["status"] == "passed":
                    for stage in REQUIRED_STAGES:
                        results[stage] = execute(stage, steps[stage], workspace, args.evidence, env, secrets)
                        if results[stage]["status"] != "passed":
                            break
            finally:
                if "cleanup" in steps:
                    results["cleanup"] = execute(
                        "cleanup", steps["cleanup"], workspace, args.evidence, env, secrets
                    )
    finally:
        workspace_removed = workspace is not None and not workspace.exists()
        if "cleanup" not in steps:
            results["cleanup"] = {"status": "passed" if workspace_removed else "failed"}
        elif not workspace_removed:
            results["cleanup"]["status"] = "failed"
        results["cleanup"]["workspace_removed"] = workspace_removed
        record["status"] = "passed" if all(result["status"] == "passed" for result in results.values()) else "failed"
        (args.evidence / "result.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"{plan['name']}: {record['status']} ({args.evidence / 'result.json'})")
    return record["status"] == "passed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=lambda value: Path(value).resolve())
    parser.add_argument("--input", required=True, type=lambda value: Path(value).resolve())
    parser.add_argument("--revision", required=True)
    parser.add_argument("--graalvm", required=True, type=lambda value: Path(value).resolve())
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--env", action="append", default=[], help="Forward and redact one environment variable")
    args = parser.parse_args()
    try:
        if platform.system() != "Linux":
            raise ValueError("Native verification currently requires Linux")
        if not re.fullmatch(r"[0-9a-f]{40}", args.revision):
            raise ValueError("Candidate revision must be a full Git commit SHA")
        if not args.input.is_file() or not (args.graalvm / "bin" / "native-image").is_file():
            raise ValueError("Supply a pinned input file and a GraalVM installation with Native Image")
        plan = json.loads(args.scenario.read_text(encoding="utf-8"))
        steps = complete_plan(plan)
        args.evidence.mkdir(parents=True)
        return 0 if verify(args, plan, steps) else 1
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
