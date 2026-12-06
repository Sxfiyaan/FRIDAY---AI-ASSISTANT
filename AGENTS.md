# FRIDAY Project Rules

- Use Python 3.11, `uv`, Pydantic, pytest, and Ruff. Add type hints everywhere.
- Never hardcode model names, API keys, or paths. Read them from `config.yaml` and `.env`.
- Use one central orchestrator with specialized tools and agents. Keep source files under 300 lines.
- Every tool must define a Pydantic schema, a risk level (`READ`, `WRITE`, `DESTRUCTIVE`, or `NEVER`), and tests.
- Each milestone ends with passing tests, an update to `docs/PROGRESS.md`, and a commit.
- Financial trades are NEVER executed autonomously.
- Keep secrets out of source control. `.env` is local-only; commit `.env.example` instead.

## Coding Rules (Karpathy-style guidelines)

Follow these on every task. For trivial changes, use judgment.

### 1. Think Before Coding

Don't assume. Don't hide confusion. Surface tradeoffs.

- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them; don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

### 2. Simplicity First

Minimum code that solves the problem. Nothing speculative.

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.
- Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

### 3. Surgical Changes

Touch only what you must. Clean up only your own mess.

- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it; don't delete it.
- Remove imports, variables and functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.
- Every changed line must trace directly to the user's request.

### 4. Goal-Driven Execution

Define success criteria. Loop until verified.

- "Add validation" -> write tests for invalid inputs, then make them pass.
- "Fix the bug" -> write a test that reproduces it, then make it pass.
- "Refactor X" -> ensure tests pass before and after.
- For multi-step tasks, state a brief plan:
  1. [Step] -> verify: [check]
  2. [Step] -> verify: [check]
  3. [Step] -> verify: [check]
- Run the full test suite before finishing. Never claim success without running it.

### Final report

List the files and functions changed, tests added, test results (before and after),
assumptions made, and any unrelated issues you noticed but did not change.
