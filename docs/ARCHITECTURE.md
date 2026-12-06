# FRIDAY Architecture

FRIDAY is a personal assistant built around one orchestrator and specialized modules. The initial milestone establishes a text-first chat path that can use either Groq or a local Ollama server through the same OpenAI-compatible API shape. Later modules for tools, memory, research, planning, coding, documents, finance, voice, and computer use plug into that core.

## Initial request path

```mermaid
flowchart LR
  User --> CLI[Typer CLI]
  CLI --> Config[Config and environment]
  CLI --> Provider[LLM provider interface]
  Provider --> Groq[Groq OpenAI-compatible API]
  Provider --> Ollama[Ollama OpenAI-compatible API]
  CLI --> Logs[JSONL activity log]
```

## Initial components

- `config.yaml` selects the provider, model, endpoint, timeout, and retry policy.
- `.env` supplies credentials and local overrides; it is never committed.
- `friday.llm` owns the provider interface and HTTP implementation. CLI code does not depend on a specific vendor.
- `friday.cli` exposes one-shot chat and an interactive REPL.
- Structured logs are written to the configured log path.
- Tests use a fake provider so they do not call a network service.

## Safety and growth

Tool execution will be centralized in the agent loop. Each tool will have a Pydantic input schema and an explicit risk level. Permission decisions and tool activity will be audited. `NEVER` actions cannot be enabled by configuration; financial trades are never performed. File and command tools will be restricted to configured workspaces, and writes or destructive actions will require the permission policy specified for their risk level.

Safety, tests, and evaluations are part of the early milestones rather than a final retrofit. New modules should keep deterministic work (such as scheduling and financial metrics) in ordinary Python, with the language model interpreting requests and explaining results.

## Milestone 0 acceptance

`friday chat "hello"` and the interactive REPL use the same chat interface. Switching between Groq and Ollama requires configuration changes only. Provider failures surface as a clear FRIDAY error, with bounded timeouts and retries.

## Milestone 1 agent path

`friday agent` sends the request and registered tool schemas to the selected provider.
The orchestrator pairs each structured tool call with its result, including validation
errors and permission denials. The model can recover by choosing another action.
After tool use, a final model call checks the draft against the request and recorded results.
Model turns and tool executions share a step budget. The loop also limits token usage,
counts tool failures, and stops repeated calls that have made no progress.

The permission engine records a pending SQLite audit entry before dispatching a tool.
An unavailable audit database prevents execution. The final entry records the permission
decision and result summary. A pending entry can remain if the process is interrupted.
File writes stage a replacement in the destination directory before committing it.
Workspace containment assumes trusted local filesystem owners; run FRIDAY with the
permissions of the user who owns those folders.
