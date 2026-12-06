import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest

from friday.safety.policy import execute
from friday.tools.registry import Arguments, Registry, Risk
from friday.tools.starter import starter_tools


def test_starter_tools_and_schemas(tmp_path: Path) -> None:
    tools = starter_tools([tmp_path])
    assert {n: t.risk for n, t in tools.items()} == {
        "get_time": Risk.READ,
        "list_dir": Risk.READ,
        "read_file": Risk.READ,
        "write_file": Risk.WRITE,
        "delete_file": Risk.DESTRUCTIVE,
    }
    assert datetime.fromisoformat(tools["get_time"].invoke("{}")).tzinfo is not None
    schema = tools["write_file"].definition["function"]["parameters"]
    assert schema["required"] == ["path", "content"]
    assert schema["additionalProperties"] is False
    args = json.dumps({"path": "note"})
    tools["write_file"].invoke(json.dumps({"path": "note", "content": "hello"}))
    assert tools["list_dir"].invoke("{}") == "note"
    assert tools["read_file"].invoke(args) == "hello"
    tools["delete_file"].invoke(args)
    assert not (tmp_path / "note").exists()


@pytest.mark.parametrize("name", ["read_file", "write_file", "delete_file", "list_dir"])
@pytest.mark.parametrize("target", ["../outside", "absolute", "note:stream", "NUL", "link"])
def test_block_unsafe_paths(tmp_path: Path, name: str, target: str) -> None:
    workspace = tmp_path / "work"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.write_text("untouched")
    if target == "absolute":
        target = str(outside)
    if target == "link":
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(tmp_path), str(workspace / "link"))
        else:
            (workspace / "link").symlink_to(tmp_path, target_is_directory=True)
        target = "link/outside"
    args = {"path": target}
    if name == "write_file":
        args["content"] = "new"
    with pytest.raises(ValueError):
        starter_tools([workspace])[name].invoke(json.dumps(args))
    assert outside.read_text() == "untouched"


def test_hardlink_and_size_limits(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    outside = tmp_path / "outside"
    outside.write_bytes(b"x" * 64001)
    os.link(outside, work / "link")
    tools = starter_tools([work])
    with pytest.raises(ValueError, match="unshared"):
        tools["read_file"].invoke('{"path":"link"}')
    tools["write_file"].invoke('{"path":"link","content":"edited"}')
    assert outside.stat().st_size == 64001
    (work / "link").write_bytes(outside.read_bytes())
    with pytest.raises(ValueError, match="64 KB"):
        tools["read_file"].invoke('{"path":"link"}')


def test_permission_denials_audited(tmp_path: Path) -> None:
    tools = Registry()

    @tools.register(Arguments, Risk.NEVER)
    def forbidden(args: Arguments) -> str:
        pytest.fail("forbidden tool executed")

    def unexpected(name: str, arguments: str) -> bool:
        pytest.fail("unexpected approval prompt")

    db = tmp_path / "audit"
    for name in ("forbidden", "unknown"):
        ok, _ = execute(tools, {Risk.NEVER: "allow"}, db, name, "{}", unexpected)
        assert not ok
    with closing(sqlite3.connect(db)) as conn:
        rows = conn.execute(
            "SELECT name, arguments, decision, summary, timestamp FROM calls ORDER BY id"
        ).fetchall()
    assert [row[:4] for row in rows] == [
        ("forbidden", "{}", "deny", "Permission denied"),
        ("unknown", "{}", "deny", "Unknown tool"),
    ]
    assert all(datetime.fromisoformat(row[4]).tzinfo for row in rows)


def test_audit_unavailable_fails_before_write(tmp_path: Path) -> None:
    with pytest.raises(sqlite3.Error):
        execute(
            starter_tools([tmp_path]),
            {Risk.WRITE: "allow"},
            tmp_path,
            "write_file",
            '{"path":"note","content":"new"}',
            lambda *_: True,
        )
    assert not (tmp_path / "note").exists()


def test_failed_replace_preserves_original(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "note"
    target.write_text("original")

    def locked(source: Path, destination: Path) -> None:
        raise PermissionError("locked")

    monkeypatch.setattr(os, "replace", locked)
    with pytest.raises(PermissionError):
        starter_tools([tmp_path])["write_file"].invoke('{"path":"note","content":"replacement"}')
    assert target.read_text() == "original"
    assert list(tmp_path.iterdir()) == [target]
