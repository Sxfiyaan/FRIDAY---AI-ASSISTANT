import json
from pathlib import Path

import pytest

from friday.agent.loop import run_agent
from friday.config import AgentSettings
from friday.llm.turn import Call, Function, Turn
from friday.tools.pc import register_pc_tools
from friday.tools.registry import Registry, Risk


def test_drive_search_excludes_pytest_copies_but_explicit_search_can_find_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    temp = tmp_path / "Temp"
    fixture = temp / "pytest-of-example" / "pytest-70" / "sufi PDF"
    real = tmp_path / "Documents" / "sufi PDF"
    for directory in (fixture, real, real.with_name("sufiPFD")):
        directory.mkdir(parents=True)
    monkeypatch.setattr("tempfile.tempdir", str(temp))
    tools = Registry()
    register_pc_tools(tools, [tmp_path], {}, Path)
    query = {"name": "sufi PDF", "kind": "folder"}
    assert tools["find_path"].invoke(json.dumps(query)) == str(real)
    assert tools["find_path"].invoke(json.dumps({**query, "folder": str(temp)})) == str(fixture)


@pytest.mark.parametrize("kind", ["file", "folder", "app"])
def test_retry_stays_in_requested_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                         kind: str) -> None:
    tools = Registry()
    register_pc_tools(tools, [tmp_path], {}, Path)
    file = tmp_path / "Documents" / "Demo"
    folder = tmp_path / "Downloads" / "Demo"
    file.parent.mkdir()
    file.touch()
    folder.mkdir(parents=True)
    monkeypatch.setattr("friday.tools.pc.installed_apps", lambda: [{"Name": "Demo", "AppID": "demo.id"}])
    lookup = "find_app" if kind == "app" else "find_path"
    args = {"name": "unknown", **({} if kind == "app" else {"kind": "either"})}
    turns = iter([Turn(tool_calls=[Call(id="q", function=Function(name=lookup, arguments=json.dumps(args)))]),
                  Turn(content="done"), Turn(content="done")])
    observed: list[str] = []

    class Provider:
        def turn(self, messages: list[dict[str, object]], tools: list[dict[str, object]],
                 max_tokens: int) -> tuple[Turn, int]:
            if messages[-1]["role"] == "tool":
                observed.append(json.loads(str(messages[-1]["content"]))["result"])
            if tools:
                available = [tool["function"]["name"] for tool in tools]
                assert lookup in available
                assert ("find_path" if kind == "app" else "find_app") not in available
            return next(turns), 100

    def retry(name: str, category: str) -> str:
        assert (name, category) == ("unknown", kind)
        return "Demo"

    config = AgentSettings(workspaces=[tmp_path], audit_db=tmp_path / "audit",
                           eval_cases=tmp_path / "cases", permissions={Risk.READ: "allow"})
    run = run_agent(f"Search for the {kind} 'unknown'", Provider(), tools, config,
                    lambda *_: False, lambda *_: pytest.fail("unexpected suggestion"), retry)
    assert run.completed and run.calls == [lookup, lookup]
    for category, marker in {"file": str(file), "folder": str(folder), "app": "demo.id"}.items():
        assert (marker in observed[0]) == (category == kind)


def test_similar_app_uses_registered_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tools = Registry()
    register_pc_tools(tools, [tmp_path], {}, Path)
    apps = [{"Name": "Microsoft Edge", "AppID": "MSEdge"}]
    monkeypatch.setattr("friday.tools.pc.installed_apps", lambda: apps)
    assert json.loads(tools["find_app"].invoke('{"name":"Ed eg"}')) == apps
