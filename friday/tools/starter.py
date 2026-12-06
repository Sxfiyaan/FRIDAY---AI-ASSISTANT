import os
from datetime import datetime
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

from pydantic import Field

from friday.tools.browser import Browser, register_browser_tools
from friday.tools.pc import pc_locations, register_pc_tools
from friday.tools.registry import Arguments, Registry, Risk
from friday.tools.youtube_account import register_account_tools


class FileArgs(Arguments):
    path: str = Field(min_length=1)


class ListArgs(FileArgs):
    path: str = "."


class WriteArgs(FileArgs):
    content: str = Field(max_length=64_000)


def starter_tools(allowed: list[Path], local_pc: bool = False,
                  websites: dict[str, str] | None = None,
                  default_browser: Browser | None = None) -> Registry:
    roots = [p.resolve(strict=True) for p in allowed]
    if not roots or not all(p.is_dir() for p in roots):
        raise ValueError("Configure at least one existing workspace directory.")
    tools = Registry()
    aliases: dict[str, Path] = {}
    if local_pc and os.name == "nt":
        drives, aliases = pc_locations()
        roots.extend(drives)

    def resolve(name: str) -> Path:
        windows = PureWindowsPath(name)
        if (windows.drive and not Path(name).is_absolute()) or name.startswith(("\\\\", "//")):
            raise ValueError("Unsupported workspace path")
        if any(
            ":" in part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
            for part in windows.parts
            if part not in {windows.anchor, ".", ".."}
        ):
            raise ValueError("Unsupported workspace path")
        given = Path(name)
        if given.parts and given.parts[0].casefold() in aliases:
            given = aliases[given.parts[0].casefold()].joinpath(*given.parts[1:])
        path = (roots[0] / given).resolve()
        if not any(path.is_relative_to(root) for root in roots):
            raise ValueError("Path outside allowed workspace")
        return path

    if local_pc and os.name == "nt":
        register_pc_tools(tools, drives, aliases, resolve)
        if websites is not None:
            register_browser_tools(tools, websites, default_browser)
            register_account_tools(tools)

        @tools.register(FileArgs, Risk.WRITE)
        def open_folder(args: FileArgs) -> str:
            """Display an existing local folder in Windows File Explorer."""
            path = resolve(args.path)
            if not path.is_dir():
                raise ValueError("Expected an existing folder")
            os.startfile(str(path), "explore")
            return f"Requested opening of folder {path}"

        @tools.register(FileArgs, Risk.WRITE)
        def open_file(args: FileArgs) -> str:
            """Open an existing file in its Windows default application after permission review."""
            path = resolve(args.path)
            if not path.is_file():
                raise ValueError("Expected an existing file")
            os.startfile(str(path))
            return f"Requested opening of file {path}"

    @tools.register(Arguments, Risk.READ)
    def get_time(args: Arguments) -> str:
        """Return the current local time including UTC offset."""
        return datetime.now().astimezone().isoformat(timespec="seconds")

    @tools.register(ListArgs, Risk.READ)
    def list_dir(args: ListArgs) -> str:
        """List immediate entry names in a workspace directory."""
        return "\n".join(sorted(p.name for p in resolve(args.path).iterdir()))

    @tools.register(FileArgs, Risk.READ)
    def read_file(args: FileArgs) -> str:
        """Read a UTF-8 workspace file of up to 64 KB."""
        path = resolve(args.path)
        if not path.is_file() or path.stat().st_nlink > 1:
            raise ValueError("Expected a regular, unshared file")
        with path.open("rb") as source:
            data = source.read(64_001)
        if len(data) > 64_000:
            raise ValueError("File exceeds 64 KB")
        return data.decode("utf-8")

    @tools.register(WriteArgs, Risk.WRITE)
    def write_file(args: WriteArgs) -> str:
        """Create or replace one UTF-8 file in an existing workspace directory."""
        path = resolve(args.path)
        if path.is_dir():
            raise ValueError("Expected a file destination")
        data = args.content.encode("utf-8")
        if len(data) > 64_000:
            raise ValueError("File exceeds 64 KB")
        with TemporaryDirectory(dir=path.parent) as staging:
            temp = Path(staging) / path.name
            temp.write_bytes(data)
            os.replace(temp, path)
        return f"Wrote {args.path}"

    @tools.register(FileArgs, Risk.DESTRUCTIVE)
    def delete_file(args: FileArgs) -> str:
        """Submit a single-file deletion to the permission engine. Call this to request
        deletion; the CLI collects any required confirmation before the file is removed.
        """
        resolve(args.path).unlink()
        return f"Deleted {args.path}"

    return tools
