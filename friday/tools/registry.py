from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import TypeVar

from pydantic import BaseModel, ConfigDict


class Risk(StrEnum):
    READ = "READ"
    WRITE = "WRITE"
    DESTRUCTIVE = "DESTRUCTIVE"
    NEVER = "NEVER"


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


A = TypeVar("A", bound=Arguments)


@dataclass(frozen=True)
class Tool:
    risk: Risk
    definition: dict[str, object]
    invoke: Callable[[str], str]


class Registry(dict[str, Tool]):
    def register(
        self, schema: type[A], risk: Risk
    ) -> Callable[[Callable[[A], str]], Callable[[A], str]]:
        def decorate(function: Callable[[A], str]) -> Callable[[A], str]:
            name = function.__name__
            if name in self:
                raise ValueError(f"Duplicate tool: {name}")
            definition = {
                "type": "function",
                "function": {
                    "name": name,
                    "description": function.__doc__,
                    "parameters": schema.model_json_schema(),
                },
            }
            self[name] = Tool(
                risk, definition, lambda raw: function(schema.model_validate_json(raw))
            )
            return function

        return decorate
