import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import yaml
from pydantic import BaseModel, Field

from friday.agent.loop import run_agent
from friday.config import AgentSettings
from friday.llm.base import LLMError
from friday.llm.turn import Call, Function, Turn, TurnProvider
from friday.tools.starter import starter_tools


class Action(BaseModel):
    name: str
    args: dict[str, str] = Field(default_factory=dict)


class Case(BaseModel):
    prompt: str
    script: list[Action]
    expected_calls: list[str]
    optional_reads: list[str] = Field(default_factory=list)
    output: str
    approval: bool = False
    expected_prompts: int = 0
    file_after: str | None = "blue notebook"


class Replay:
    """Drive real tools deterministically and report the results they actually returned."""

    def __init__(self, case: Case) -> None:
        self.script = iter(case.script)

    def turn(
        self,
        messages: list[dict[str, object]],
        tools: list[dict[str, object]],
        max_tokens: int,
    ) -> tuple[Turn, int]:
        action = next(self.script, None)
        if action:
            call = Call(
                id=f"call_{len(messages)}",
                function=Function(name=action.name, arguments=json.dumps(action.args)),
            )
            return Turn(tool_calls=[call]), 0
        results = [json.loads(str(m["content"]))["result"] for m in messages if m["role"] == "tool"]
        return Turn(content="\n".join(results) or "Hello"), 0


def evaluate(config: AgentSettings, provider: TurnProvider | None = None) -> tuple[list[str], bool]:
    cases = [
        Case.model_validate(item)
        for item in yaml.safe_load(config.eval_cases.read_text(encoding="utf-8"))
    ]
    if not cases:
        raise ValueError("Empty evaluation suite")
    reports: list[str] = []
    passed = 0
    for case in cases:
        start = perf_counter()
        with TemporaryDirectory() as temp:
            root = Path(temp) / "work"
            root.mkdir()
            note = root / "notes.txt"
            note.write_text("blue notebook", encoding="utf-8")
            local = config.model_copy(
                update={"workspaces": [root], "audit_db": root.parent / "audit"}
            )
            prompts = 0

            def confirm(name: str, arguments: str, approval: bool = case.approval) -> bool:
                nonlocal prompts
                if name in {"get_time", "list_dir", "read_file"}:
                    # Fixture reads are approved; mutation decisions are specified per case.
                    return True
                prompts += 1
                return approval

            try:
                run = run_agent(
                    case.prompt, provider or Replay(case), starter_tools([root]), local, confirm
                )
                actual = note.read_text(encoding="utf-8") if note.exists() else None
                audited: list[str] = []
                if local.audit_db.exists():
                    with closing(sqlite3.connect(local.audit_db)) as db:
                        audited = [
                            row[0] for row in db.execute("SELECT name FROM calls ORDER BY id")
                        ]
                required = [name for name in run.calls if name not in case.optional_reads]
                ok = (
                    run.completed
                    and audited == run.calls
                    and required == case.expected_calls
                    and re.search(case.output, run.answer, re.IGNORECASE) is not None
                    and prompts == case.expected_prompts
                    and actual == case.file_after
                )
                detail = f"{run.steps} steps"
                if not ok:
                    detail += f", calls={run.calls!r}, answer={run.answer[:180]!r}"
            except LLMError as exc:
                ok = False
                detail = str(exc)
        passed += int(ok)
        reports.append(
            f"{'PASS' if ok else 'FAIL'} {case.prompt} "
            f"({detail}, {(perf_counter() - start) * 1000:.0f} ms)"
        )
    reports.append(f"Pass rate {passed}/{len(cases)} ({100 * passed / len(cases):.0f}%)")
    return reports, passed == len(cases)
