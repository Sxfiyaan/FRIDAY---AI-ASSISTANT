import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from friday.agent.loop import run_agent
from friday.cli import app
from friday.config import AgentSettings, load_settings
from friday.llm.openai_compatible import OpenAICompatibleProvider
from friday.llm.turn import Call, Function, Turn
from friday.tools.registry import Risk
from friday.tools.starter import starter_tools


def call(name: str, raw: str = "{}") -> Turn:
    return Turn(tool_calls=[Call(id="first", function=Function(name=name, arguments=raw))])


class Script:
    def __init__(self, *turns: Turn) -> None:
        self.turns = iter(turns)
        self.requests: list[tuple[list[dict[str, object]], list[dict[str, object]]]] = []

    def turn(
        self, messages: list[dict[str, object]], tools: list[dict[str, object]], max_tokens: int
    ) -> tuple[Turn, int]:
        assert max_tokens > 0
        self.requests.append((list(messages), tools))
        return next(self.turns), 100


@pytest.fixture
def config(tmp_path: Path) -> AgentSettings:
    return AgentSettings(
        workspaces=[tmp_path],
        audit_db=tmp_path / "audit",
        eval_cases=tmp_path / "cases",
        permissions={Risk.READ: "allow"},
    )


def test_recover_invalid_args_then_verify(config: AgentSettings) -> None:
    script = Script(
        call("read_file", "{bad"), call("get_time"), Turn(content="draft"), Turn(content="verified")
    )
    run = run_agent(
        "what time?", script, starter_tools(config.workspaces), config, lambda *_: False
    )
    assert run.completed and run.answer == "verified"
    assert run.steps == 6
    feedback = script.requests[1][0][-1]
    assert feedback["tool_call_id"] == "first" and not json.loads(feedback["content"])["ok"]
    assert script.requests[-1][1] == []
    assert script.requests[-1][0][-2]["content"] == "draft"


@pytest.mark.parametrize(
    ("limit", "turns", "reason"),
    [
        ({"max_steps": 1}, [call("get_time")], "step budget"),
        ({"token_budget": 1}, [], "token budget"),
        ({"max_failures": 1}, [call("unknown")], "tool failures"),
        ({}, [call("get_time"), call("get_time", "{ }")], "repeated tool call"),
        ({}, [Turn()], "empty answer"),
        ({}, [call("get_time"), Turn(content="draft"), call("get_time")], "verification"),
    ],
)
def test_stop_conditions(
    config: AgentSettings, limit: dict[str, int], turns: list[Turn], reason: str
) -> None:
    config = config.model_copy(update=limit)
    run = run_agent(
        "go", Script(*turns), starter_tools(config.workspaces), config, lambda *_: False
    )
    assert not run.completed and reason in run.answer


@pytest.mark.parametrize(("report_all", "expected"), [(True, "300"), (False, "unavailable")])
def test_cli_tool_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, report_all: bool, expected: str
) -> None:
    workspace = tmp_path / "work"
    workspace.mkdir()
    settings = load_settings()
    assert settings.agent
    settings.agent.workspaces = [workspace]
    settings.agent.audit_db = tmp_path / "audit"
    settings.selected_provider().api_key = "offline-test"
    monkeypatch.setattr("friday.cli.load_settings", lambda: settings)
    clock = iter([10.0, 12.0])
    monkeypatch.setattr("friday.cli.perf_counter", lambda: next(clock))
    requests: list[dict[str, Any]] = []
    turns = iter(
        [
            call("write_file", '{"path":"demo","content":"ok"}'),
            Turn(content="draft"),
            Turn(content="finished"),
        ]
    )

    def post(url: str, **kwargs: Any) -> httpx.Response:
        requests.append(json.loads(json.dumps(kwargs["json"])))
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [{"message": next(turns).model_dump(exclude_none=True)}],
                "usage": {"total_tokens": 100} if report_all or len(requests) != 2 else {},
            },
        )

    monkeypatch.setattr(httpx, "post", post)
    result = CliRunner().invoke(app, ["agent", "write demo"], input="y\n")
    assert result.exit_code == 0, result.output
    assert "Allow write_file" in result.output and "finished" in result.output
    assert result.output.rstrip().endswith(f"finished\n\nTime taken: 2.00 s | Tokens used: {expected}")
    assert (workspace / "demo").read_text() == "ok"
    assert requests[0]["tools"] and "tools" not in requests[-1]
    assert requests[1]["messages"][-1]["role"] == "tool"


def test_eval_cli() -> None:
    result = CliRunner().invoke(app, ["eval"])
    assert result.exit_code == 0, result.output
    assert "10/10 (100%)" in result.output


def test_rate_limit_waits_before_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load_settings()
    provider = OpenAICompatibleProvider(settings.selected_provider(), settings.request)
    request = httpx.Request("POST", "https://example.invalid")
    responses = iter(
        [
            httpx.Response(429, headers={"retry-after": "3"}, request=request),
            httpx.Response(
                200, json={"choices": [{"message": {"content": "ok"}}]}, request=request
            ),
        ]
    )
    waits: list[float] = []
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr("friday.llm.openai_compatible.time.sleep", waits.append)
    turn, _ = provider.turn([], [], 100)
    assert turn.content == "ok" and waits == [3]


def test_batched_calls_keep_results_paired(config: AgentSettings) -> None:
    batch = call("get_time")
    second = call("list_dir").tool_calls[0]
    second.id = "second"
    batch.tool_calls.append(second)
    script = Script(batch, Turn(content="draft"), Turn(content="checked"))
    run = run_agent(
        "time and files", script, starter_tools(config.workspaces), config, lambda *_: False
    )
    assert run.completed and run.calls == ["get_time", "list_dir"]
    results = script.requests[1][0][-2:]
    assert [m["tool_call_id"] for m in results] == ["first", "second"]
    assert all(json.loads(m["content"])["ok"] for m in results)
