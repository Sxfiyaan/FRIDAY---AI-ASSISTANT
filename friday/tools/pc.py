"""Windows drive, known-folder and Start menu discovery for local PC mode."""

import ctypes
import json
import os
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path

from pydantic import Field

from friday.tools.registry import Arguments, Registry, Risk


class SearchArgs(Arguments):
    name: str = Field(min_length=1, description="Part or all of the file or folder name")
    folder: str | None = Field(default=None, description="Optional folder to search within")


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


def matching_paths(name: str, roots: list[Path]) -> str:
    query = name.strip().casefold()
    if not query or "/" in query or "\\" in query:
        raise ValueError("Supply a file or folder name and optionally a separate search folder.")
    matches: list[str] = []
    skipped = 0

    def inaccessible(error: OSError) -> None:
        nonlocal skipped
        skipped += 1

    for root in roots:
        for current, dirs, files in os.walk(root, onerror=inaccessible):
            directory = Path(current)
            for entry in (*dirs, *files):
                if query in entry.casefold():
                    matches.append(str(directory / entry))
                    if len(matches) == 50:
                        return "\n".join([*matches, "First 50 matches. Narrow the name or folder."])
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
    result = "\n".join(matches) or "No matches in searched folders."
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
        return matching_paths(args.name, roots)

    @tools.register(AppArgs, Risk.READ)
    def find_app(args: AppArgs) -> str:
        """Find registered Windows Start menu apps by display name. Use an exact name to launch."""
        matches = [
            app for app in installed_apps() if args.name.casefold() in app["Name"].casefold()
        ]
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
