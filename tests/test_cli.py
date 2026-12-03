"""Public CLI contract tests; fixtures contain synthetic data only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "devcontainer-startup-trace"
CONTAINER_ID = "a" * 64
OTHER_ID = "b" * 64
SECRET = "SYNTHETIC_PRIVATE_TOKEN_do_not_echo"


def success(container_id=CONTAINER_ID):
    return json.dumps({"outcome": "success", "containerId": container_id,
                       "remoteUser": "node", "remoteWorkspaceFolder": "/workspace"})


def inspect_record(container_id=CONTAINER_ID, running=True):
    return [{"Id": container_id, "State": {"Running": running},
             "Config": {"Env": ["PRIVATE_TOKEN=" + SECRET]}}]


class CliTests(unittest.TestCase):
    def run_cli(self, trace, *args, inspect_data=None, json_output=True):
        with tempfile.TemporaryDirectory(prefix="test-cli-", dir=ROOT) as directory:
            directory = Path(directory)
            trace_path = directory / "launch.log"
            trace_path.write_text(trace, encoding="utf-8")
            command = [sys.executable, str(CLI), str(trace_path)]
            if inspect_data is not None:
                inspect_path = directory / "inspect.json"
                inspect_path.write_text(json.dumps(inspect_data), encoding="utf-8")
                command.extend(["--inspect", str(inspect_path)])
            command.extend(args)
            if json_output:
                command.append("--json")
            result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True,
                                    timeout=10)
            self.assertNotIn(SECRET, result.stdout + result.stderr)
            self.assertNotIn("Traceback (most recent call last)", result.stderr)
            return result

    def assert_report(self, result, exit_code, status, **fields):
        self.assertEqual(result.returncode, exit_code, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["status"], status)
        self.assertIn(report["last_hook"], (None, "initializeCommand", "onCreateCommand",
                      "updateContentCommand", "postCreateCommand", "postStartCommand",
                      "postAttachCommand"))
        self.assertIn(report["engine_state"], (None, "running", "stopped"))
        self.assertIn(report["container_match"], ("matched", "unverified", "unavailable"))
        for key, value in fields.items():
            self.assertEqual(report[key], value, key)
        return report

    def test_official_success_is_ready(self):
        self.assert_report(self.run_cli(success()), 0, "ready", last_hook=None,
                           engine_state=None, container_match="unavailable")

    def test_container_started_alone_is_incomplete(self):
        self.assert_report(self.run_cli("[120 ms] Container started\n"), 1,
                           "container_started", last_hook=None)

    def test_started_hook_is_not_completion(self):
        self.assert_report(self.run_cli(
            "[100 ms] Container started\n"
            "[200 ms] Running the postCreateCommand from devcontainer.json...\n"
            "[201 ms] echo " + SECRET + "\n"), 1, "lifecycle_started",
            last_hook="postCreateCommand")

    def test_success_with_observed_expected_hook(self):
        trace = "Running the postCreateCommand from devcontainer.json...\n" + success()
        self.assert_report(self.run_cli(trace, "--expect-hook", "postCreateCommand"),
                           0, "ready", last_hook="postCreateCommand")

    def test_expected_hook_missing_does_not_pass(self):
        result = self.run_cli(success(), "--expect-hook", "postCreateCommand")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "ready")
        self.assertFalse(report["expected_hook_observed"])

    def test_official_error_redacts_message(self):
        trace = json.dumps({"outcome": "error", "message": SECRET})
        self.assert_report(self.run_cli(trace), 1, "failed")

    def test_error_after_started_hook_wins(self):
        trace = "Running the postCreateCommand from devcontainer.json...\n"
        trace += json.dumps({"outcome": "error", "message": SECRET})
        self.assert_report(self.run_cli(trace), 1, "failed", last_hook="postCreateCommand")

    def test_official_ndjson_log_records(self):
        trace = "\n".join([
            json.dumps({"type": "text", "level": 3, "timestamp": 1700000000000,
                        "text": "Container started"}),
            json.dumps({"type": "text", "level": 3, "timestamp": 1700000000100,
                        "text": "Running the postCreateCommand from devcontainer.json..."}),
            success(),
        ])
        self.assert_report(self.run_cli(trace), 0, "ready", last_hook="postCreateCommand")

    def test_last_observed_hook_is_reported(self):
        trace = "Running the postCreateCommand from devcontainer.json...\n"
        trace += "Running the postStartCommand from devcontainer.json...\n" + success()
        self.assert_report(self.run_cli(trace), 0, "ready", last_hook="postStartCommand")

    def test_unknown_and_empty_input(self):
        for trace in ("", "arbitrary application output " + SECRET):
            with self.subTest(trace=bool(trace)):
                self.assert_report(self.run_cli(trace), 2, "unknown")

    def test_application_success_text_is_not_official_outcome(self):
        for trace in ("build completed successfully", "echo '{\"outcome\":\"success\"}'",
                      json.dumps({"type": "text", "text": success()})):
            with self.subTest(trace=trace):
                self.assert_report(self.run_cli(trace), 2, "unknown")

    def test_logged_command_embedding_started_marker_is_unknown(self):
        trace = "[123 ms] Start: Run: echo Container started\n"
        self.assert_report(self.run_cli(trace), 2, "unknown")

    def test_start_event_requires_container_identity(self):
        trace = 'Log: startEventSeen#data ' + json.dumps({
            "Action": "start", "Actor": {"ID": CONTAINER_ID}})
        self.assert_report(self.run_cli(trace), 2, "unknown")
        self.assert_report(self.run_cli(trace, "--container-id", CONTAINER_ID),
                           1, "container_started")
        self.assert_report(self.run_cli(trace, "--container-id", OTHER_ID),
                           2, "unknown")

    def test_ndjson_start_event_requires_matching_identity(self):
        message = 'Log: startEventSeen#data ' + json.dumps({
            "Action": "start", "Actor": {"ID": CONTAINER_ID}})
        trace = json.dumps({"type": "text", "level": 3, "text": message})
        self.assert_report(self.run_cli(trace, "--container-id", CONTAINER_ID),
                           1, "container_started")

    def test_multiple_outcomes_are_invalid(self):
        for tail in (success(), json.dumps({"outcome": "error", "message": SECRET})):
            with self.subTest(tail=tail):
                self.assertEqual(self.run_cli(success() + "\n" + tail).returncode, 2)

    def test_running_inspect_matches_official_outcome(self):
        self.assert_report(self.run_cli(success(), inspect_data=inspect_record()),
                           0, "ready", engine_state="running", container_match="matched")

    def test_running_snapshot_cannot_prove_lifecycle_completion(self):
        self.assert_report(self.run_cli("Container started\n", "--container-id", CONTAINER_ID,
                                       inspect_data=inspect_record()),
                           1, "container_started", engine_state="running",
                           container_match="matched")

    def test_stopped_later_snapshot_does_not_erase_startup_success(self):
        result = self.run_cli(success(), inspect_data=inspect_record(running=False))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["engine_state"], "stopped")
        self.assertEqual(report["container_match"], "matched")

    def test_inspect_without_identity_is_not_attributed(self):
        self.assert_report(self.run_cli("Container started\n", inspect_data=inspect_record()),
                           1, "container_started", engine_state=None,
                           container_match="unverified")

    def test_mismatched_explicit_id_and_outcome_are_invalid(self):
        self.assertEqual(self.run_cli(success(), "--container-id", OTHER_ID).returncode, 2)

    def test_mismatched_inspect_is_invalid(self):
        self.assertEqual(self.run_cli(success(), inspect_data=inspect_record(OTHER_ID)).returncode, 2)

    def test_missing_trace_file_is_clean_error(self):
        result = subprocess.run([sys.executable, str(CLI), str(ROOT / "does-not-exist.log"),
                                 "--json"], cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)

    def test_malformed_inspect_is_invalid(self):
        self.assertEqual(self.run_cli(success(), inspect_data={"unexpected": SECRET}).returncode, 2)

    def test_human_output_redacts_raw_failure(self):
        result = self.run_cli(json.dumps({"outcome": "error", "message": SECRET}),
                              json_output=False)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.strip() or result.stderr.strip())

    def test_help(self):
        result = subprocess.run([sys.executable, str(CLI), "--help"], cwd=ROOT,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0)
        for option in ("--inspect", "--container-id", "--expect-hook", "--json"):
            self.assertIn(option, result.stdout)


if __name__ == "__main__":
    unittest.main()
