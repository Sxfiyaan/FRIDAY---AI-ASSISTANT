"""Open web destinations and dispatch history controls to a Windows browser window."""

import os
import re
import subprocess
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from pydantic import Field, HttpUrl

from friday.tools.registry import Arguments, Registry, Risk

Browser = Literal["brave", "edge", "chrome", "firefox"]
EXECUTABLES = {"brave": "brave.exe", "edge": "msedge.exe", "chrome": "chrome.exe", "firefox": "firefox.exe"}


class WebsiteArgs(Arguments):
    site: str = Field(min_length=1, description="Configured site name or HTTP(S) address")
    browser: Browser | None = None


class NavigationArgs(Arguments):
    action: Literal["back", "forward", "refresh"]
    browser: Browser | None = None


class VideoArgs(Arguments):
    query: str = Field(min_length=1, max_length=300, description="Video or song title and optional artist")
    browser: Browser | None = None


class YouTubePageArgs(Arguments):
    page: Literal["history", "playlists", "playlist", "comments"]
    target_id: str | None = Field(default=None, description="Playlist ID or video ID for comments")
    browser: Browser | None = None


def open_address(address: str, browser: Browser | None) -> None:
    import winreg

    url = HttpUrl(address)
    if url.username or url.password:
        raise ValueError("Use a web address without embedded credentials.")
    if browser is None:
        os.startfile(str(url))
        return
    executable = EXECUTABLES[browser]
    key = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{executable}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, key) as entry:
                path = Path(os.path.expandvars(winreg.QueryValueEx(entry, None)[0]).strip('"'))
        except FileNotFoundError:
            continue
        if path.is_absolute() and path.is_file() and path.name.casefold() == executable:
            subprocess.Popen([str(path), str(url)])
            return
    raise ValueError(f"Windows has no registered executable for {browser}.")


def browser_window(browser: Browser | None) -> tuple[int, str]:
    import win32api
    import win32gui
    import win32process
    from pywintypes import error

    eligible = {EXECUTABLES[browser]} if browser else set(EXECUTABLES.values())
    windows: list[tuple[int, str]] = []

    def inspect(hwnd: int, unused: object) -> bool:
        if windows or not win32gui.IsWindowVisible(hwnd):
            return True
        if win32gui.GetClassName(hwnd) not in {"Chrome_WidgetWin_1", "MozillaWindowClass"}:
            return True
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        try:
            process = win32api.OpenProcess(0x1000, False, pid)
            try:
                executable = Path(win32process.GetModuleFileNameEx(process, 0)).name.casefold()
            finally:
                process.Close()
        except error:
            return True
        if executable in eligible:
            windows.append((hwnd, executable))
        return True

    win32gui.EnumWindows(inspect, None)
    if not windows:
        raise ValueError(f"No visible {browser or 'supported browser'} window.")
    return windows[0]


def navigate(action: str, browser: Browser | None) -> str:
    import win32gui

    hwnd, executable = browser_window(browser)
    # WM_APPCOMMAND targets one window. SMTO_ABORTIFHUNG bounds a stalled browser.
    command = {"back": 1, "forward": 2, "refresh": 3}[action]
    win32gui.SendMessageTimeout(hwnd, 0x0319, hwnd, command << 16, 2, 2000)
    return f"Sent {action} to {executable}."


class CurrentVideoArgs(Arguments):
    browser: Browser | None = None


def current_video_id(browser: Browser | None) -> str:
    hwnd, _ = browser_window(browser)
    # Read only the browser's native address bar; never return unrelated URLs to the model.
    script = f"$handle = [IntPtr]{hwnd}\n" + r"""
Add-Type -AssemblyName UIAutomationClient
$ui = [System.Windows.Automation.AutomationElement]
$root = $ui::FromHandle($handle)
$edit = New-Object System.Windows.Automation.PropertyCondition ($ui::ControlTypeProperty),([System.Windows.Automation.ControlType]::Edit)
foreach ($item in $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $edit)) {
    if ($item.Current.ClassName -in @('OmniboxViewViews','BraveOmniboxViewViews') -or $item.Current.AutomationId -eq 'urlbar-input') {
        $item.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value
        break
    }
}
"""
    address = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, check=True, timeout=12,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
    url = urlsplit(address if "://" in address else "https://" + address)
    if url.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        video = parse_qs(url.query).get("v", [""])[0] if url.path == "/watch" else ""
        if url.path.startswith(("/shorts/", "/live/")):
            video = url.path.split("/")[2]
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
            return video
    raise ValueError("Could not identify a YouTube video in the active tab. Supply its link.")


def youtube_result(query: str) -> tuple[str, str]:
    from yt_dlp import YoutubeDL

    if not query.strip():
        raise ValueError("Supply a video or song title.")
    with YoutubeDL({"extract_flat": True, "quiet": True, "socket_timeout": 10,
                    "retries": 1, "extractor_retries": 1}) as client:
        result = client.extract_info(f"ytsearch1:{query.strip()}", download=False)
        entry = next(iter((result or {}).get("entries") or []), None)
    if not entry or not re.fullmatch(r"[A-Za-z0-9_-]{11}", entry.get("id") or ""):
        raise ValueError("No matching YouTube video found.")
    return entry["id"], entry.get("title") or query


def register_browser_tools(tools: Registry, websites: dict[str, str],
                           default_browser: Browser | None = None) -> None:
    @tools.register(CurrentVideoArgs, Risk.READ)
    def current_youtube_video(args: CurrentVideoArgs) -> str:
        """Get the YouTube video ID from the active browser tab for requests about 'this video'."""
        return current_video_id(args.browser or default_browser)

    @tools.register(WebsiteArgs, Risk.WRITE)
    def open_website(args: WebsiteArgs) -> str:
        """Open a configured site by name or an explicit web address. Prefer the alias for named sites."""
        site = args.site.strip()
        address = websites.get(site.casefold(), site)
        if "://" not in address:
            if not re.fullmatch(r"(?:[\w-]+\.)+[\w-]+(?::\d+)?(?:[/?#][^\s]*)?", address):
                raise ValueError("Supply a configured website name or an HTTP(S) address.")
            address = "https://" + address
        browser = args.browser or default_browser
        open_address(address, browser)
        return f"Requested opening of {address} in {browser or 'the default browser'}."

    @tools.register(NavigationArgs, Risk.WRITE)
    def navigate_browser(args: NavigationArgs) -> str:
        """Go back, forward or refresh the active tab of the frontmost matching browser window."""
        return navigate(args.action, args.browser or default_browser)

    @tools.register(VideoArgs, Risk.WRITE)
    def play_youtube(args: VideoArgs) -> str:
        """Find the top matching YouTube video for a title or song and open its watch page for playback."""
        base = websites.get("youtube")
        if not base:
            raise ValueError("Configure the youtube website address first.")
        video_id, title = youtube_result(args.query)
        open_address(f"{base.rstrip('/')}/watch?v={video_id}&autoplay=1", args.browser or default_browser)
        return f"Requested YouTube playback of {title} (video ID {video_id})."

    @tools.register(YouTubePageArgs, Risk.WRITE)
    def open_youtube_page(args: YouTubePageArgs) -> str:
        """Open watch history, playlist library, a specific playlist, or a video's comments section."""
        base = websites.get("youtube")
        if not base:
            raise ValueError("Configure the youtube website address first.")
        if args.page == "playlist":
            if not re.fullmatch(r"[A-Za-z0-9_-]+", args.target_id or ""):
                raise ValueError("Supply the playlist ID from the YouTube link.")
            path = f"playlist?list={args.target_id}"
        elif args.page == "comments":
            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", args.target_id or ""):
                raise ValueError("Supply the video ID from the YouTube link.")
            path = f"watch?v={args.target_id}#comments"
        else:
            path = f"feed/{args.page}"
        open_address(f"{base.rstrip('/')}/{path}", args.browser or default_browser)
        return f"Requested opening of YouTube {args.page}."
