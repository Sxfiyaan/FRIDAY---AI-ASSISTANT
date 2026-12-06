import json
import os
from pathlib import Path

import pytest

from friday.safety.policy import execute
from friday.tools.registry import Risk
from friday.tools.starter import starter_tools

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows desktop integration")


def test_pc_folder_alias_and_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work = tmp_path / "project"
    downloads = tmp_path / "redirected"
    work.mkdir()
    downloads.mkdir()
    monkeypatch.setattr(
        "friday.tools.starter.pc_locations", lambda: ([tmp_path], {"downloads": downloads})
    )
    tools = starter_tools([work], True)
    locations = json.loads(tools["list_locations"].invoke("{}"))
    assert locations["folders"]["downloads"] == str(downloads)
    tools["write_file"].invoke('{"path":"Downloads/hello.txt","content":"hello"}')
    assert (downloads / "hello.txt").read_text() == "hello"
    assert tools["list_dir"].invoke('{"path":"downloads"}') == "hello.txt"
    (work / "HELLO.txt").touch()
    assert len(tools["find_path"].invoke('{"name":"hello.txt"}').splitlines()) == 2
    assert tools["find_path"].invoke('{"name":"HELLO","folder":"Downloads"}') == str(
        downloads / "hello.txt"
    )
    assert tools["read_file"].invoke(json.dumps({"path": str(downloads / "hello.txt")})) == "hello"
    assert "open_app" not in starter_tools([work])


def test_pc_app_lookup_and_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("friday.tools.starter.pc_locations", lambda: ([tmp_path], {}))
    apps = [{"Name": "Demo", "AppID": "demo.one"}, {"Name": "Demo", "AppID": "demo.two"}]
    monkeypatch.setattr("friday.tools.pc.installed_apps", lambda: apps)
    launches: list[str] = []
    monkeypatch.setattr(os, "startfile", launches.append)
    tools = starter_tools([tmp_path], True)
    assert json.loads(tools["find_app"].invoke('{"name":"DEMO"}')) == apps
    with pytest.raises(ValueError, match="unique"):
        tools["open_app"].invoke('{"name":"Demo"}')
    for allowed in [False, True]:
        ok, _ = execute(
            tools,
            {Risk.WRITE: "ask"},
            tmp_path / "audit",
            "open_app",
            '{"name":"demo.one"}',
            lambda *_, decision=allowed: decision,
        )
        assert ok == allowed
        assert len(launches) == int(allowed)
    assert launches == [r"shell:AppsFolder\demo.one"]


def test_search_skips_directory_junctions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import _winapi

    drive = tmp_path / "drive"
    outside = tmp_path / "other"
    drive.mkdir()
    outside.mkdir()
    (outside / "example.txt").touch()
    _winapi.CreateJunction(str(outside), str(drive / "shortcut"))
    monkeypatch.setattr("friday.tools.starter.pc_locations", lambda: ([drive], {}))
    tools = starter_tools([drive], True)
    assert "No matches" in tools["find_path"].invoke('{"name":"example.txt"}')


def test_denied_pc_read_returns_no_file_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("friday.tools.starter.pc_locations", lambda: ([tmp_path], {}))
    target = tmp_path / "personal.txt"
    target.write_text("private fixture")
    tools = starter_tools([tmp_path], True)
    ok, result = execute(
        tools,
        {Risk.READ: "ask"},
        tmp_path / "audit",
        "read_file",
        '{"path":"personal.txt"}',
        lambda *_: False,
    )
    assert not ok and result == "Permission denied"
