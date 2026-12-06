import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from friday.tools.registry import Registry, Risk

Decision = Literal["allow", "ask", "deny"]
Confirm = Callable[[str, str], bool]


def execute(
    registry: Registry,
    rules: dict[Risk, Decision],
    database: Path,
    name: str,
    arguments: str,
    confirm: Confirm,
    tool_permissions: dict[str, Decision] | None = None,
) -> tuple[bool, str]:
    tool = registry.get(name)
    decision = rules.get(tool.risk, "deny") if tool and tool.risk != Risk.NEVER else "deny"
    if decision != "deny" and tool_permissions:
        decision = tool_permissions.get(name, decision)
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS calls (
            id INTEGER PRIMARY KEY, timestamp TEXT, name TEXT, arguments TEXT,
            decision TEXT, summary TEXT)""")
        row = db.execute(
            "INSERT INTO calls VALUES(NULL,?,?,?,?,?)",
            (datetime.now(UTC).isoformat(), name, arguments, decision, "Pending"),
        ).lastrowid
        db.commit()
        if decision == "ask":
            decision = "allow" if confirm(name, arguments) else "deny"
        success = False
        if tool is None:
            result = "Unknown tool"
        elif decision == "deny":
            result = "Permission denied"
        else:
            try:
                result = tool.invoke(arguments)
                success = True
            except Exception as exc:  # noqa: BLE001
                # The tool boundary turns ordinary plugin failures into model feedback.
                result = str(exc)
        db.execute(
            "UPDATE calls SET decision=?, summary=? WHERE id=?", (decision, result[:240], row)
        )
        db.commit()
    return success, result
