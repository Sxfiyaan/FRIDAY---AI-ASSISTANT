import json
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from friday.cli import app
from friday.config import load_settings
from friday.llm.turn import Call, Function, Turn
from friday.tools.pc import matching_paths


def test_search_orders_exact_spacing_and_typo(tmp_path: Path) -> None:
    for name in ("sufiPDF", "sufi PDF", "suifPDF", "unrelated"):
        (tmp_path / name).mkdir()
    (tmp_path / "sufiPDF.txt").touch()
    assert matching_paths("sufiPDF", [tmp_path], "folder") == str(tmp_path / "sufiPDF")
    (tmp_path / "sufiPDF").rmdir()
    assert matching_paths("sufiPDF", [tmp_path], "folder").splitlines() == [
        str(tmp_path / name) for name in ("sufi PDF", "suifPDF")
    ]
    assert matching_paths("unknown", [tmp_path]) == "No matches in searched folders."


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop integration")
@pytest.mark.parametrize(("names", "response", "selected"), [
    (["sufi PDF"], "y", "sufi PDF"),
    (["sufi PDF"], "n", None),
    (["sufi PDF", "sufiPFD"], "2", "sufiPFD"),
])
def test_cli_followup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, names: list[str],
                      response: str, selected: str | None) -> None:
    settings = load_settings()
    assert settings.agent
    settings.agent.workspaces = [tmp_path]
    settings.agent.audit_db = tmp_path / "audit"
    monkeypatch.setattr("friday.cli.load_settings", lambda: settings)
    monkeypatch.setattr("friday.tools.starter.pc_locations", lambda: ([tmp_path], {}))
    launches: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda path, *args: launches.append(path))
    for name in names:
        (tmp_path / name).mkdir()
    search = Call(id="search", function=Function(
        name="find_path", arguments=json.dumps({"name": "sufipdf", "kind": "folder"})))
    turns = iter([Turn(tool_calls=[search]), Turn(content="done"), Turn(content="done")])

    class Provider:
        def turn(self, messages: list[dict[str, object]], tools: list[dict[str, object]],
                 max_tokens: int) -> tuple[Turn, int]:
            return next(turns), 100

    monkeypatch.setattr("friday.cli.make_provider", lambda _: Provider())
    result = CliRunner().invoke(app, ["agent", "Find sufipdf"], input=response + "\n")
    assert result.exit_code == 0, result.output
    assert "No exact match" in result.output
    assert launches == ([str(tmp_path / selected)] if selected else [])
