"""Load typed application settings from YAML and local environment."""

import os
from pathlib import Path
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from friday.safety.policy import Decision
from friday.tools.browser import Browser
from friday.tools.registry import Risk


class ProviderSettings(BaseModel):
    base_url: str
    model: str
    api_key_env: str
    api_key: str | None = None


class RequestSettings(BaseModel):
    timeout_seconds: float = Field(default=60, gt=0)
    retries: int = Field(default=2, ge=0, le=10)


class LoggingSettings(BaseModel):
    path: Path = Path("logs/friday.jsonl")


class AgentSettings(BaseModel):
    local_pc: bool = False
    websites: dict[str, str] = Field(default_factory=dict)
    default_browser: Browser | None = None
    workspaces: list[Path] = Field(min_length=1)
    audit_db: Path
    eval_cases: Path
    permissions: dict[Risk, Decision]
    tool_permissions: dict[str, Decision] = Field(default_factory=dict)
    max_steps: int = Field(default=16, ge=1)
    max_failures: int = Field(default=3, ge=1)
    token_budget: int = Field(default=32000, ge=1)


class Settings(BaseModel):
    provider: Literal["groq", "ollama"]
    providers: dict[str, ProviderSettings]
    request: RequestSettings = RequestSettings()
    logging: LoggingSettings = LoggingSettings()
    agent: AgentSettings | None = None

    def selected_provider(self) -> ProviderSettings:
        return self.providers[self.provider]


def load_settings(path: Path | None = None) -> Settings:
    """Read config.yaml and .env, with environment values taking precedence."""
    load_dotenv()
    path = path or Path(os.getenv("FRIDAY_CONFIG", "config.yaml"))
    if not path.is_file():
        raise FileNotFoundError(f"Configuration file not found: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for provider in raw.get("providers", {}).values():
        env_name = provider.get("api_key_env", "")
        if env_name:
            env_value = os.getenv(env_name)
            if env_value:
                provider["api_key"] = env_value
    settings = Settings.model_validate(raw)
    if settings.agent:
        agent = settings.agent
        agent.workspaces = [(path.parent / p).resolve() for p in agent.workspaces]
        agent.audit_db = (path.parent / agent.audit_db).resolve()
        agent.eval_cases = (path.parent / agent.eval_cases).resolve()
    return settings
