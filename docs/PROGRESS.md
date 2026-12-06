# FRIDAY Progress

## Milestone 0: Foundation

Status: implementation complete; automated checks pass. Live-provider verification remains.

- Added project rules and architecture documentation.
- Added YAML plus `.env` settings for Groq and Ollama.
- Added a shared OpenAI-compatible chat provider with bounded timeouts/retries and streaming.
- Added `friday chat` and `friday repl` commands with JSONL activity logging.
- Added offline fake-provider and config environment-override tests; `pytest` passes (3 tests).
- Ruff passes (`uv run ruff check .`).
- Set Ollama as the default provider with the configured local model `qwen3.5:9b`.
- Configured Groq model `openai/gpt-oss-120b`, listed as a production model in [Groq's model docs](https://console.groq.com/docs/models). Add `GROQ_API_KEY` to local `.env` before selecting Groq.
- A real-provider smoke test still requires a running Ollama server or valid Groq credentials and is not part of the offline test suite.
- Milestone commit: pending.

## Milestone 1 — Agent loop, permissions and evaluations

Completed December 6, 2026. The CLI agent selects tools, feeds results or errors back
to the model, obtains approval for mutations under the default policy, and verifies its
answer after tool use. The five starter tools are registered with typed schemas and
risk levels. Tool dispatch is audited to SQLite. Loop, step, token and failure limits
bound each run.

| Check | Result |
| --- | --- |
| Baseline before implementation | 3 pytest tests passed |
| Full suite after implementation | 39 pytest tests passed |
| Ruff | Passed |
| Offline scripted evaluation | 10/10 in isolated workspaces |
| Final live Groq evaluation | 10/10, 1–8 steps per case, 0.86–11.77 seconds per case |

Live testing exposed conversational confirmation instead of tool dispatch, valid
preliminary file reads, and provider rate limiting. The delete tool now describes
the CLI approval flow, the evaluation accepts preliminary reads where appropriate,
and non-streaming retries honor numeric Retry-After values within the request timeout.
Each mutation case checks the actual file state and the number of approval prompts.
The live score is one observed run; Ollama was not exercised for this milestone.

### Windows PC access

Enabled local-drive discovery, Windows known-folder aliases, file and folder name search,
and Start menu app lookup and launch. The configured CLI policy asks for each read,
write and destructive action. The evaluation runner approves fixture reads inside its
temporary workspace. Verified Downloads resolution and Notepad discovery on this PC.
App launch dispatch was tested with a simulated launcher. The full suite increased
from 39 to 43 passing tests; Ruff and all ten offline evaluation cases passed.
