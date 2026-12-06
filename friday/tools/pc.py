"""Windows drive, known-folder and Start menu discovery for local PC mode."""

import ctypes
import json
import os
import stat
import subprocess
from collections.abc import Callable
from itertools import chain
from pathlib import Path
from tempfile import gettempdir
from typing import Literal

from pydantic import Field

from friday.tools.registry import Arguments, Registry, Risk


class SearchArgs(Arguments):
    name: str = Field(min_length=1, description="Part or all of the file or folder name")
    folder: str | None = Field(default=None, description="Optional folder to search within")
    kind: Literal["file", "folder", "either"] = "either"


class AppArgs(Arguments):
    name: str = Field(min_length=1)


def pc_locations() -> tuple[list[Path], dict[str, Path]]:
    import winreg

    kernel = ctypes.windll.kernel32
    mask = kernel.GetLogicalDrives()
    drives = []
    for index in range(26):
        if mask & (1 << index):
            drive = Path(f"{chr(65 + index)}:\\")
            if kernel.GetDriveTypeW(str(drive)) in {2, 3, 5, 6} and drive.is_dir():
                drives.append(drive)
    aliases = {"home": Path.home()}
    names = {
        "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
        "desktop": "Desktop",
        "documents": "Personal",
        "pictures": "My Pictures",
        "music": "My Music",
        "videos": "My Video",
        "favorites": "Favorites",
        "appdata": "AppData",
        "localappdata": "Local AppData",
    }
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
    ) as key:
        for alias, value in names.items():
            try:
                path = Path(os.path.expandvars(winreg.QueryValueEx(key, value)[0])).resolve()
            except FileNotFoundError:
                continue
            if any(path.is_relative_to(drive) for drive in drives):
                aliases[alias] = path
    return drives, aliases


def installed_apps() -> list[dict[str, str]]:
    command = (
        "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
        "ConvertTo-Json -Compress -InputObject @(Get-StartApps | Select-Object Name,AppID)"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return json.loads(result.stdout)


def one_typo(left: str, right: str) -> bool:
    """Recognize one insertion, deletion, substitution or neighboring-letter swap."""
    if len(left) < 4 or abs(len(left) - len(right)) > 1:
        return False
    if len(left) > len(right):
        left, right = right, left
    for i, char in enumerate(left):
        if char == right[i]:
            continue
        if len(left) != len(right):
            return left[i:] == right[i + 1:]
        return (left[i + 1:] == right[i + 1:] or
                (left[i:i + 2] == right[i:i + 2][::-1] and left[i + 2:] == right[i + 2:]))
    return True


def matching_paths(name: str, roots: list[Path], kind: str = "either",
                   *, drive_search: bool = False) -> str:
    literal = name.strip().casefold()
    query = "".join(literal.split())
    if not query or "/" in query or "\\" in query:
        raise ValueError("Supply a file or folder name and optionally a separate search folder.")
    exact: list[str] = []
    spacing: list[str] = []
    matches: list[str] = []
    typos: list[str] = []
    skipped = 0
    temp = Path(gettempdir()).resolve() if drive_search else None

    def inaccessible(error: OSError) -> None:
        nonlocal skipped
        skipped += 1

    for root in roots:
        for current, dirs, files in os.walk(root, onerror=inaccessible):
            directory = Path(current)
            if directory == temp:
                dirs[:] = [child for child in dirs if not child.casefold().startswith("pytest-of-")]
            entries = dirs if kind == "folder" else files if kind == "file" else chain(dirs, files)
            for entry in entries:
                compact = "".join(entry.casefold().split())
                if entry.casefold() == literal:
                    group = exact
                elif query == compact:
                    group = spacing
                elif query in compact:
                    group = matches
                elif one_typo(query, compact):
                    group = typos
                else:
                    continue
                if len(group) < 51:
                    group.append(str(directory / entry))
            for child in dirs.copy():
                try:
                    info = (directory / child).lstat()
                    # Windows name-surrogate tags include directory junctions and symlinks.
                    if (
                        stat.S_ISLNK(info.st_mode)
                        or getattr(info, "st_reparse_tag", 0) & 0x20000000
                    ):
                        dirs.remove(child)
                except OSError as error:
                    inaccessible(error)
                    dirs.remove(child)
    ranked = exact or spacing + matches + typos
    result = "\n".join(ranked[:50]) or "No matches in searched folders."
    if len(ranked) > 50:
        result += "\nFirst 50 matches. Narrow the name or folder."
    return f"{result}\nSkipped {skipped} inaccessible locations." if skipped else result


def register_pc_tools(
    tools: Registry,
    drives: list[Path],
    aliases: dict[str, Path],
    resolve_path: Callable[[str], Path],
) -> None:
    @tools.register(Arguments, Risk.READ)
    def list_locations(args: Arguments) -> str:
        """Show accessible local drives and known folder aliases such as Downloads or Desktop."""
        return json.dumps(
            {
                "drives": list(map(str, drives)),
                "folders": {key: str(path) for key, path in aliases.items()},
            }
        )

    @tools.register(SearchArgs, Risk.READ)
    def find_path(args: SearchArgs) -> str:
        """Find existing files and folders by name on local drives. Use a known folder to narrow search."""
        roots = [resolve_path(args.folder)] if args.folder else drives
        return matching_paths(args.name, roots, args.kind, drive_search=args.folder is None)

    @tools.register(AppArgs, Risk.READ)
    def find_app(args: AppArgs) -> str:
        """Find registered Windows Start menu apps by display name. Use an exact name to launch."""
        name = args.name.strip().casefold()
        if not name:
            raise ValueError("Supply an application name.")
        query = "".join(name.split())
        apps = installed_apps()
        exact = [app for app in apps if name in (app["Name"].casefold(), app["AppID"].casefold())]
        if exact:
            return json.dumps(exact, ensure_ascii=False)
        matches = []
        for app in apps:
            words = app["Name"].casefold().split()
            compact = "".join(words)
            if query in compact or any(one_typo(query, part) for part in [compact, *words]):
                matches.append(app)
        return json.dumps(matches, ensure_ascii=False)

    @tools.register(AppArgs, Risk.WRITE)
    def open_app(args: AppArgs) -> str:
        """Launch one registered app by exact display name or AppID through the permission engine."""
        matches = [
            app
            for app in installed_apps()
            if args.name.casefold() in (app["Name"].casefold(), app["AppID"].casefold())
        ]
        if len(matches) != 1:
            raise ValueError("Use find_app and select one exact, unique app name or AppID.")
        os.startfile("shell:AppsFolder\\" + matches[0]["AppID"])
        return f"Requested launch of {matches[0]['Name']}"
