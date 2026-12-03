#!/usr/bin/env python3
"""Check saved traces from the official CLI and Docker on a disposable project."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import uuid


TOOL = Path(__file__).resolve().parents[1] / "devcontainer-startup-trace"
CONTAINER_IMAGE = "alpine:3.22.2@sha256:4b7ce07002c69e8f3d704a9c5d6fd3053be500b7f1c69fc0d80990c2ad8dd412"


def run(*command, **kwargs):
    return subprocess.run(command, text=True, capture_output=True, timeout=180, **kwargs)


def start_fixture(workspace, label):
    config = workspace / ".devcontainer"
    config.mkdir()
    (config / "devcontainer.json").write_text(json.dumps({
        "name": "devcontainer-startup-trace smoke",
        "image": CONTAINER_IMAGE,
        "remoteUser": "root",
        "updateRemoteUserUID": False,
        "shutdownAction": "none",
        "postCreateCommand": "printf devtrace-hook-ran",
        "waitFor": "postCreateCommand",
    }), encoding="utf-8")
    environment = dict(os.environ, npm_config_cache=str(workspace / "npm-cache"))
    result = run("npx", "--yes", "--package=@devcontainers/cli@0.91.0", "--", "devcontainer",
                 "up", "--workspace-folder", str(workspace), "--id-label", label,
                 "--log-level", "trace", "--log-format", "json", env=environment)
    if result.returncode:
        raise RuntimeError(f"fixture devcontainer up exited {result.returncode}: {result.stderr[-1200:]}")
    outcome = json.loads(result.stdout)
    assert outcome["outcome"] == "success"
    assert "devtrace-hook-ran" in result.stderr
    return outcome, result.stderr


def find_hook_start(trace):
    for index, line in enumerate(trace):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        progress_start = (entry.get("type") == "progress" and
                          entry.get("name") == "Running postCreateCommand..." and
                          entry.get("status") == "running")
        raw_start = (entry.get("type") in ("text", "raw") and
                     "Running the postCreateCommand from " in entry.get("text", ""))
        if progress_start or raw_start:
            return index
    raise AssertionError("official CLI did not record a postCreateCommand start")


def check_report(workspace, outcome, logs):
    container_id = outcome["containerId"]
    snapshot = run("docker", "container", "inspect", container_id, check=True)
    inspect_file = workspace / "inspect.json"
    inspect_file.write_text(snapshot.stdout, encoding="utf-8")
    trace = logs.splitlines(keepends=True)
    first_hook = find_hook_start(trace)
    cases = [
        ("after-start", trace[:first_hook], 1, "container_started", False),
        ("during-hook", trace[:first_hook + 1], 1, "lifecycle_started", True),
        ("complete", trace + [json.dumps(outcome)], 0, "ready", True),
    ]
    for name, lines, code, status, hook_seen in cases:
        trace_file = workspace / (name + ".log")
        trace_file.write_text("\n".join(line.rstrip("\r\n") for line in lines), encoding="utf-8")
        result = run(str(TOOL), str(trace_file), "--inspect", str(inspect_file),
                     "--container-id", container_id, "--expect-hook", "postCreateCommand", "--json")
        assert result.returncode == code, (name, result.stdout, result.stderr)
        report = json.loads(result.stdout)
        assert report["status"] == status and report["expected_hook_observed"] is hook_seen, (name, report)
        assert report["container_match"] == "matched" and report["engine_state"] == "running", report
        print(f"{name}: {status}; Docker snapshot matched")


def main():
    with tempfile.TemporaryDirectory(prefix="devtrace-docker-") as directory:
        label = f"devtrace.smoke={uuid.uuid4().hex}"
        try:
            workspace = Path(directory)
            outcome, logs = start_fixture(workspace, label)
            check_report(workspace, outcome, logs)
        finally:
            owned = run("docker", "container", "ls", "-aq", "--filter", "label=" + label, check=True)
            if ids := owned.stdout.split():
                run("docker", "container", "rm", "-f", *ids, check=True)


if __name__ == "__main__":
    main()
