"""User-authorized YouTube Data API operations."""

import os
from typing import Any, Literal

from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from pydantic import Field

from friday.tools.registry import Arguments, Registry, Risk

SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
TOKEN_URI = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3/"


def client_settings() -> tuple[str, str]:
    client_id = os.getenv("FRIDAY_YOUTUBE_CLIENT_ID", "")
    secret = os.getenv("FRIDAY_YOUTUBE_CLIENT_SECRET", "")
    if not client_id or not secret:
        raise ValueError("Set FRIDAY_YOUTUBE_CLIENT_ID and FRIDAY_YOUTUBE_CLIENT_SECRET in .env "
                         "from a Google Desktop OAuth client with YouTube Data API v3 enabled.")
    return client_id, secret


def youtube_login() -> None:
    import win32cred

    client_id, secret = client_settings()
    flow = InstalledAppFlow.from_client_config({"installed": {
        "client_id": client_id, "client_secret": secret,
        "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": TOKEN_URI,
        "redirect_uris": ["http://localhost"],
    }}, scopes=[SCOPE])
    credentials = flow.run_local_server(port=0, prompt="consent", timeout_seconds=180)
    if not credentials.refresh_token:
        raise ValueError("Google did not issue offline access. Run youtube-login again.")
    win32cred.CredWrite({"Type": win32cred.CRED_TYPE_GENERIC,
                         "TargetName": f"FRIDAY/YouTube/{client_id}",
                         "CredentialBlob": credentials.refresh_token.encode("utf-8"),
                         "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE})


def youtube_session() -> AuthorizedSession:
    import win32cred
    from pywintypes import error

    client_id, secret = client_settings()
    try:
        record = win32cred.CredRead(f"FRIDAY/YouTube/{client_id}", win32cred.CRED_TYPE_GENERIC)
    except error as exc:
        if exc.winerror == 1168:
            raise ValueError("Connect YouTube first with 'uv run friday youtube-login'.") from exc
        raise
    return AuthorizedSession(Credentials(None, refresh_token=record["CredentialBlob"].decode(),
                             client_id=client_id, client_secret=secret, token_uri=TOKEN_URI))


class VideoTarget(Arguments):
    video_id: str = Field(pattern=r"^[A-Za-z0-9_-]{11}$", description="Verified YouTube video ID")


class RatingArgs(VideoTarget):
    rating: Literal["like", "dislike"]


class CommentArgs(VideoTarget):
    text: str = Field(min_length=1, max_length=10000, description="Exact user-approved comment")


class SubscriptionArgs(Arguments):
    channel: str = Field(pattern=r"^(UC[A-Za-z0-9_-]{22}|@[^\s/?#]+|[A-Za-z0-9_-]{11})$",
                         description="Verified channel ID, @handle, or video ID for its creator")
    subscribed: bool


def request(session: AuthorizedSession, method: str, resource: str,
            params: dict[str, str], body: dict[str, Any] | None = None) -> dict[str, Any]:
    response = session.request(method, API + resource, params=params, json=body, timeout=20)
    if not response.ok:
        raise ValueError(f"YouTube {resource} returned HTTP {response.status_code}: "
                         f"{response.json()['error']['message']}")
    return response.json() if response.content else {}


def register_account_tools(tools: Registry) -> None:
    @tools.register(RatingArgs, Risk.WRITE)
    def rate_youtube_video(args: RatingArgs) -> str:
        """Set your like or dislike on a specific YouTube video."""
        with youtube_session() as session:
            request(session, "POST", "videos/rate", {"id": args.video_id, "rating": args.rating})
        return f"Set rating to {args.rating} for {args.video_id}."

    @tools.register(CommentArgs, Risk.WRITE)
    def comment_on_youtube(args: CommentArgs) -> str:
        """Post the user's exact comment once on the identified YouTube video."""
        if not args.text.strip():
            raise ValueError("Supply the comment text.")
        with youtube_session() as session:
            result = request(session, "POST", "commentThreads", {"part": "snippet"}, {"snippet": {
                "videoId": args.video_id, "topLevelComment": {"snippet": {"textOriginal": args.text}}
            }})
        return f"Posted comment {result['id']} on {args.video_id}."

    @tools.register(SubscriptionArgs, Risk.WRITE)
    def set_youtube_subscription(args: SubscriptionArgs) -> str:
        """Subscribe or unsubscribe the connected YouTube account for one identified channel."""
        with youtube_session() as session:
            channel = args.channel
            if channel.startswith("@"):
                items = request(session, "GET", "channels", {"part": "id", "forHandle": channel})["items"]
                if len(items) != 1:
                    raise ValueError(f"No unique YouTube channel for {channel}.")
                channel = items[0]["id"]
            elif len(channel) == 11:
                items = request(session, "GET", "videos", {"part": "snippet", "id": channel})["items"]
                if len(items) != 1:
                    raise ValueError("Could not identify the video's channel.")
                channel = items[0]["snippet"]["channelId"]
            items = request(session, "GET", "subscriptions", {
                "part": "id", "mine": "true", "forChannelId": channel})["items"]
            if args.subscribed and not items:
                request(session, "POST", "subscriptions", {"part": "snippet"}, {"snippet": {
                    "resourceId": {"kind": "youtube#channel", "channelId": channel}}})
            elif not args.subscribed and items:
                request(session, "DELETE", "subscriptions", {"id": items[0]["id"]})
        return f"{'Subscribed' if args.subscribed else 'Unsubscribed'}: {args.channel}."
