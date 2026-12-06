from typing import Literal, Protocol

from pydantic import BaseModel, Field


class Function(BaseModel):
    name: str
    arguments: str


class Call(BaseModel):
    id: str = Field(min_length=1)
    type: Literal["function"] = "function"
    function: Function


class Turn(BaseModel):
    role: Literal["assistant"] = "assistant"
    content: str | None = None
    tool_calls: list[Call] = Field(default_factory=list)


class TurnProvider(Protocol):
    def turn(
        self,
        messages: list[dict[str, object]],
        tools: list[dict[str, object]],
        max_tokens: int,
    ) -> tuple[Turn, int]: ...
