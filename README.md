# devcontainer-startup-trace

An offline evidence summary for a single Dev Containers startup attempt. It reads a saved trace, reports the last supported phase and outcome, and can compare a separately saved Docker or Podman inspect snapshot with the intended container ID.

Requires Python 3.9 or later.

Use it when `devcontainer up` or the Dev Containers extension appears stuck. The report shows whether the engine started the container and how far initialization visibly progressed.

## Try a release without installing

Download the executable and checksum into a temporary directory. [GitHub release](https://github.com/erossx/devcontainer-startup-trace/releases/tag/v0.1.0)

```sh
trace_tool_dir="$(mktemp -d)"
cd "$trace_tool_dir" || exit 2
curl -fLO https://github.com/erossx/devcontainer-startup-trace/releases/download/v0.1.0/devcontainer-startup-trace || exit 2
curl -fLO https://github.com/erossx/devcontainer-startup-trace/releases/download/v0.1.0/SHA256SUMS || exit 2
shasum -a 256 -c SHA256SUMS && chmod +x ./devcontainer-startup-trace || exit 2
./devcontainer-startup-trace /path/to/trace.log
```

Linux users can use `sha256sum -c SHA256SUMS`. Remove the temporary directory when finished. To update, repeat these steps with a newer release and its matching checksum file.

## Usage

```text
./devcontainer-startup-trace TRACE [--inspect FILE] [--container-id ID]
                                  [--expect-hook postCreateCommand] [--json]
```

```sh
./devcontainer-startup-trace /path/to/trace.log
./devcontainer-startup-trace /path/to/trace.log --expect-hook postCreateCommand
./devcontainer-startup-trace /path/to/trace.log \
  --inspect /path/to/inspect.json --container-id FULL_CONTAINER_ID --json
```

`TRACE` must contain one startup attempt, as plain text or the official Dev Containers CLI `--log-format json` output. Use a separate file for each attempt. `--expect-hook` checks for the specified hook's start marker. Use it when that hook should have started for this attempt. `--json` produces a structured report for scripts.

Inspect data is optional. The analyzer checks the container identity before attributing the snapshot's engine state to the attempt. Supply the intended full container ID explicitly when the trace does not establish it. A matched ID associates the snapshot with the intended container at the time of inspection.

| Exit code | Meaning |
| --- | --- |
| `0` | The CLI reported success and any requested hook start marker was observed. |
| `1` | Startup is incomplete, failure evidence was found, or a requested hook start marker is missing. |
| `2` | Input is invalid or the result is unknown. |

A `ready` status means the CLI reported success. If a requested hook marker is absent, the report retains `ready`, sets `expected_hook_observed` to false, and exits 1. The engine snapshot and startup outcome describe separate moments. The last observed phase can help narrow the investigation when a log ends early. Background-hook completion, application health, and a diagnosis of the underlying cause require additional evidence.

## Collect input, if needed

The analyzer reads the files you give it. To capture a new trace, use the official CLI in a workspace you intend to launch. `devcontainer up` starts the container and can run project lifecycle commands.

From that workspace, with the official `devcontainer` CLI already available:

```sh
devcontainer up --workspace-folder . --log-level trace > trace.log 2>&1
```

Or request the official JSON log format:

```sh
devcontainer up --workspace-folder . --log-level trace --log-format json > trace.log 2>&1
```

For Podman, configure the official CLI for your environment, for example by adding `--docker-path podman`. If a launch is still blocked, inspect the current saved trace from a separate terminal; an in-progress trace is necessarily incomplete.

After identifying the intended container's full ID, use it to save a snapshot with the corresponding engine. Replace `FULL_CONTAINER_ID` in the command.

```sh
docker inspect FULL_CONTAINER_ID > inspect.json
# For a Podman container, use this instead:
podman inspect FULL_CONTAINER_ID > inspect.json
```

Keep the inspect JSON separate from the trace. The report emits phase names and status fields. Share the report if the original trace or snapshot contains private paths, command arguments, or environment values.

## Scope and motivation

- During a cold Compose start, the container was running while lifecycle commands were still pending. [November 8 report](https://github.com/devcontainers/cli/issues/1354)
- During container creation with Podman on Windows, the engine showed the container running while VS Code remained on the startup screen. [November 10 report](https://github.com/devcontainers/cli/issues/1355)

## Development

From a source checkout with Python 3.9 or newer:

```sh
python3 -m unittest discover -s tests -v
```

The unit suite uses synthetic captures. The Linux CI job also starts a disposable Docker container using the official CLI, compares its real inspect result, and checks three cut points in the capture. The Podman path uses a fixture.

## License

MIT. See [LICENSE](LICENSE).
