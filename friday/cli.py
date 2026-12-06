"""Typer command line interface for FRIDAY."""

import json
import sqlite3
from collections.abc import Iterator
from time import perf_counter
from typing import cast

import typer

from friday.agent.evaluation import evaluate
from friday.agent.loop import run_agent
from friday.config import AgentSettings, Settings, load_settings
from friday.llm import LLMError, LLMProvider, OpenAICompatibleProvider
from friday.llm.base import Message
from friday.logging import log_event
from friday.tools.starter import starter_tools
from friday.tools.youtube_account import youtube_login

app = typer.Typer(help="FRIDAY personal assistant")


def make_provider(settings: Settings) -> OpenAICompatibleProvider:
    provider = settings.selected_provider()
    if settings.provider == "groq" and not provider.api_key:
        raise LLMError(f"Missing {provider.api_key_env}; add it to your local .env file.")
    return OpenAICompatibleProvider(provider, settings.request)


def reply(provider: LLMProvider, messages: list[Message], stream: bool) -> str:
    output = provider.chat(messages, stream=stream)
    if isinstance(output, str):
        typer.echo(output)
        return output
    chunks = cast(Iterator[str], output)
    text = ""
    for chunk in chunks:
        typer.echo(chunk, nl=False)
        text += chunk
    typer.echo()
    return text


@app.command()
def chat(text: str = typer.Argument(..., help="Message to send to FRIDAY")) -> None:
    """Send a single message."""
    try:
        settings = load_settings()
        provider = make_provider(settings)
        messages: list[Message] = [{"role": "user", "content": text}]
        answer = reply(provider, messages, stream=False)
        log_event(settings.logging.path, "chat.completed", provider=settings.provider,
                  input=text, output=answer)
    except (OSError, ValueError, LLMError) as exc:
        typer.echo(f"FRIDAY: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command()
def repl() -> None:
    """Start an interactive streaming chat session."""
    try:
        settings = load_settings()
        provider = make_provider(settings)
        messages: list[Message] = []
        typer.echo("FRIDAY ready. Type /exit to leave.")
        while True:
            user_text = typer.prompt("You", prompt_suffix=": ")
            if user_text.strip().lower() in {"/exit", "/quit"}:
                return
            messages.append({"role": "user", "content": user_text})
            answer = reply(provider, messages, stream=True)
            messages.append({"role": "assistant", "content": answer})
            log_event(settings.logging.path, "chat.turn", provider=settings.provider,
                      input=user_text, output=answer)
    except (OSError, ValueError, LLMError) as exc:
        typer.echo(f"FRIDAY: {exc}", err=True)
        raise typer.Exit(code=1) from exc


def agent_config(settings: Settings) -> AgentSettings:
    if settings.agent is None:
        raise ValueError("Add an agent section to the selected configuration.")
    return settings.agent


def confirm_tool(name: str, arguments: str) -> bool:
    try:
        return typer.confirm(f"Allow {name} with arguments {json.dumps(arguments)}?", default=False)
    except typer.Abort:
        return False


def choose_match(name: str, paths: list[str]) -> str | None:
    typer.echo(f"No exact match for {name!r} in the folders searched.")
    try:
        if len(paths) == 1:
            typer.echo(f'Similar match: "{paths[0]}"')
            if typer.confirm("Is this the one you meant? Open it now?", default=False):
                return paths[0]
            return None
        for index, path in enumerate(paths, 1):
            typer.echo(f"{index}. {path}")
        while True:
            index = typer.prompt("Which match should I open? Enter a number, or 0 to skip", default=0)
            if 0 <= index <= len(paths):
                return paths[index - 1] if index else None
            typer.echo(f"Choose a number from 0 to {len(paths)}.")
    except typer.Abort:
        return None


def ask_name(name: str, kind: str) -> str:
    label = "file or folder" if kind == "either" else kind
    typer.echo(f"No exact or similar {label} found for {name!r} in this search.")
    try:
        return typer.prompt("Enter another name, or press Enter to stop", default="", show_default=False)
    except typer.Abort:
        return ""


@app.command()
def agent(text: str) -> None:
    """Complete one request with workspace tools and approval prompts."""
    start = perf_counter()
    try:
        settings = load_settings()
        config = agent_config(settings)
        tools = starter_tools(config.workspaces, config.local_pc, config.websites, config.default_browser)
        run = run_agent(text, make_provider(settings), tools,
                        config, confirm_tool, choose_match, ask_name)
        elapsed = perf_counter() - start
        tokens = f"{run.tokens_used:,}" if run.tokens_used is not None else "unavailable"
        typer.echo(run.answer)
        typer.echo(f"\nTime taken: {elapsed:.2f} s | Tokens used: {tokens}")
        if not run.completed:
            raise typer.Exit(1)
    except (OSError, ValueError, sqlite3.Error, LLMError) as exc:
        typer.echo(f"FRIDAY: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command("eval")
def eval_command(live: bool = False) -> None:
    """Evaluate the agent in temporary workspaces, optionally with the configured model."""
    try:
        settings = load_settings()
        reports, passed = evaluate(agent_config(settings), make_provider(settings) if live else None)
        for line in reports:
            typer.echo(line)
        if not passed:
            raise typer.Exit(1)
    except (OSError, ValueError, sqlite3.Error, LLMError) as exc:
        typer.echo(f"FRIDAY: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command("youtube-login")
def connect_youtube() -> None:
    """Connect a Google account for YouTube ratings, comments and subscriptions."""
    try:
        load_settings()
        youtube_login()
    except (ValueError, OSError) as exc:
        typer.echo(f"FRIDAY: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo("YouTube account connected.")


if __name__ == "__main__":
    app()
