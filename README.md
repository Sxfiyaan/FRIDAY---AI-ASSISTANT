# FRIDAY

FRIDAY is a personal assistant designed around a central orchestrator, specialized modules, persistent memory, evaluation, and explicit safety controls. This repository starts with Milestone 0: text chat through a provider-neutral interface.

## Setup

1. Install Python 3.11+ and `uv`.
2. Run `uv sync --dev`.
3. Copy `.env.example` to `.env` and add `GROQ_API_KEY` if using Groq.
4. Set `provider` and its exact `model` in `config.yaml`. For Ollama, check the installed identifiers with `ollama list`.
5. Run `uv run friday chat "Hello"` or `uv run friday repl`.

Groq and Ollama use the same OpenAI-compatible chat interface. Set `provider: groq` or `provider: ollama` in `config.yaml` to switch. Ollama defaults to `http://localhost:11434/v1` and does not require a secret in a standard local setup.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the initial design and [docs/PROGRESS.md](docs/PROGRESS.md) for milestone status.

## Workspace agent

Run `uv run friday agent "List the files in my workspace"` for a tool-enabled request.
The agent can check local time, list directories, and read, write or delete individual files.
On Windows, `agent.local_pc: true` enables local drive access with your Windows account's
permissions. Use names such as `Downloads/hello.txt` or `Desktop` for known folders,
or ask the agent to find files, folders and Start menu apps by name. Plain relative
paths still use `work/`. Searching, listing folders, opening folders in Explorer and
launching registered apps run immediately. Opening or reading individual files, writing
files and deleting files prompt for approval. The `agent.tool_permissions` settings
control individual tools within the allowed risk levels.

For a named lookup, specify a file, folder or app. Exact names take priority.
If only similar names exist, the CLI offers matches of the requested type. If none
match, enter another name to retry or press Enter to stop. Whole-drive searches
skip pytest's temporary test folders. You can still search those folders explicitly.
Set `local_pc: false` to restrict tools to the configured workspaces.
Configure allowed folders, permissions, budgets and the SQLite audit destination in
the `agent` section of `config.yaml`. Agent paths are relative to the configuration file.
The audit database records tool arguments, including requested file contents, and result
summaries. Tool results, including filenames and file contents returned by tools,
are sent to the selected model provider.

Run `uv run friday eval` for the ten scripted scenarios or `uv run friday eval --live`
to measure the selected provider. Both use temporary workspaces, fixture files and scripted
approval decisions. The runner checks tool calls, audit records, final answers and file state,
reports steps and latency per case, and exits with an error if any case fails.
