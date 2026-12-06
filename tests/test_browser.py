import json

import pytest

from friday.config import load_settings
from friday.tools import browser
from friday.tools.registry import Registry, Risk


@pytest.fixture
def tools() -> Registry:
    agent = load_settings().agent
    assert agent is not None
    registry = Registry()
    browser.register_browser_tools(registry, agent.websites, agent.default_browser)
    return registry


@pytest.mark.parametrize(("name", "args", "suffix", "selected"), [
    ("open_website", {"site": "TradingView"}, "tradingview.com/", "brave"),
    ("open_website", {"site": "SWIGGY"}, "swiggy.com/", "brave"),
    ("open_website", {"site": "Amazon", "browser": "edge"}, "amazon.in/", "edge"),
    ("open_website", {"site": "example.org/path"}, "example.org/path", "brave"),
    ("open_youtube_page", {"page": "history"}, "/feed/history", "brave"),
    ("open_youtube_page", {"page": "playlists"}, "/feed/playlists", "brave"),
    ("open_youtube_page", {"page": "playlist", "target_id": "PLsample"}, "/playlist?list=PLsample", "brave"),
    ("open_youtube_page", {"page": "comments", "target_id": "abcdefghijk"}, "v=abcdefghijk#comments", "brave"),
    ("play_youtube", {"query": "unforgetable song"}, "watch?v=abcdefghijk&autoplay=1", "brave"),
])
def test_destinations(tools: Registry, monkeypatch: pytest.MonkeyPatch, name: str,
                      args: dict[str, str], suffix: str, selected: str) -> None:
    opened: list[tuple[str, str]] = []
    monkeypatch.setattr(browser, "open_address", lambda url, app: opened.append((url, app)))
    monkeypatch.setattr(browser, "youtube_result", lambda query: ("abcdefghijk", "Test song"))
    tools[name].invoke(json.dumps(args))
    assert len(opened) == 1 and opened[0][0].endswith(suffix) and opened[0][1] == selected
    assert tools[name].risk == Risk.WRITE


def test_browser_controls(tools: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser, "navigate", lambda action, app: f"{action} {app}")
    for action in ("back", "forward", "refresh"):
        assert tools["navigate_browser"].invoke(json.dumps({"action": action})) == f"{action} brave"
    monkeypatch.setattr(browser, "current_video_id", lambda app: f"video from {app}")
    assert tools["current_youtube_video"].invoke("{}") == "video from brave"
    assert tools["current_youtube_video"].risk == Risk.READ


@pytest.mark.parametrize("site", ["file:///private.txt", "javascript:alert(1)", "unknown name"])
def test_invalid_destination(tools: Registry, site: str) -> None:
    with pytest.raises(ValueError):
        tools["open_website"].invoke(json.dumps({"site": site}))
