import json
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest

from friday.safety.policy import execute
from friday.tools import youtube_account as yt
from friday.tools.registry import Registry, Risk


@pytest.fixture
def tools() -> Registry:
    registry = Registry()
    yt.register_account_tools(registry)
    return registry


@pytest.mark.parametrize(("name", "arguments", "method", "resource"), [
    ("rate_youtube_video", {"video_id": "abcdefghijk", "rating": "like"}, "POST", "videos/rate"),
    ("rate_youtube_video", {"video_id": "abcdefghijk", "rating": "dislike"}, "POST", "videos/rate"),
    ("comment_on_youtube", {"video_id": "abcdefghijk", "text": "Exact text!"}, "POST", "commentThreads"),
    ("set_youtube_subscription", {"channel": "@creator", "subscribed": True}, "POST", "subscriptions"),
    ("set_youtube_subscription", {"channel": "abcdefghijk", "subscribed": False}, "DELETE", "subscriptions"),
])
def test_approved_account_actions(tools: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                  name: str, arguments: dict[str, Any], method: str, resource: str) -> None:
    calls: list[tuple[str, str, dict[str, str], dict[str, Any] | None]] = []
    monkeypatch.setattr(yt, "youtube_session", lambda: nullcontext(None))

    def api(session: object, verb: str, endpoint: str, params: dict[str, str],
            body: dict[str, Any] | None = None) -> dict[str, Any]:
        calls.append((verb, endpoint, params, body))
        if endpoint == "channels":
            return {"items": [{"id": "channel-id"}]}
        if endpoint == "videos":
            return {"items": [{"snippet": {"channelId": "channel-id"}}]}
        if verb == "GET":
            assert params["forChannelId"] == "channel-id" and params["mine"] == "true"
            return {"items": [] if arguments["subscribed"] else [{"id": "subscription-id"}]}
        return {"id": "comment-id"}

    monkeypatch.setattr(yt, "request", api)
    for allow in [False, True]:
        ok, _ = execute(tools, {Risk.WRITE: "ask"}, tmp_path / "audit", name, json.dumps(arguments),
                        lambda *_, answer=allow: answer)
        assert ok == allow
        if not allow:
            assert calls == []
    verb, endpoint, params, body = calls[-1]
    assert (verb, endpoint) == (method, resource)
    if name == "comment_on_youtube":
        assert body and body["snippet"]["topLevelComment"]["snippet"]["textOriginal"] == arguments["text"]
    elif name == "rate_youtube_video":
        assert params == {"id": arguments["video_id"], "rating": arguments["rating"]}
    elif method == "DELETE":
        assert params == {"id": "subscription-id"}
    else:
        assert body and body["snippet"]["resourceId"]["channelId"] == "channel-id"


def test_missing_client_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FRIDAY_YOUTUBE_CLIENT_ID", raising=False)
    with pytest.raises(ValueError, match="Desktop OAuth client"):
        yt.client_settings()
