"""OpenAI-compatible chat completions client for hosted or local providers."""

import json
import time
from collections.abc import Iterator, Sequence

import httpx

from friday.config import ProviderSettings, RequestSettings
from friday.llm.base import ChatOutput, LLMError, Message
from friday.llm.turn import Turn


class OpenAICompatibleProvider:
    def __init__(self, provider: ProviderSettings, request: RequestSettings) -> None:
        if not provider.model.strip():
            raise LLMError("Set the selected provider's model in config.yaml.")
        self.provider = provider
        self.request = request

    def chat(
        self,
        messages: Sequence[Message],
        tools: list[dict[str, object]] | None = None,
        stream: bool = False,
    ) -> ChatOutput:
        payload: dict[str, object] = {
            "model": self.provider.model,
            "messages": list(messages),
            "stream": stream,
        }
        if tools:
            payload["tools"] = tools
        headers = {"Authorization": f"Bearer {self.provider.api_key or ''}"}
        endpoint = f"{self.provider.base_url.rstrip('/')}/chat/completions"
        if stream:
            return self._stream(endpoint, headers, payload)
        return self._completion(endpoint, headers, payload)[0].content or ""

    def turn(
        self, messages: list[dict[str, object]], tools: list[dict[str, object]], max_tokens: int,
    ) -> tuple[Turn, int]:
        payload: dict[str, object] = {
            "model": self.provider.model, "messages": messages, "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
        return self._completion(
            f"{self.provider.base_url.rstrip('/')}/chat/completions",
            {"Authorization": f"Bearer {self.provider.api_key}"} if self.provider.api_key else {},
            payload,
        )

    def _completion(
        self, endpoint: str, headers: dict[str, str], payload: dict[str, object],
    ) -> tuple[Turn, int]:
        for attempt in range(self.request.retries + 1):
            try:
                response = httpx.post(
                    endpoint, headers=headers, json=payload,
                    timeout=self.request.timeout_seconds,
                )
                response.raise_for_status()
                data = response.json()
                message = Turn.model_validate(data["choices"][0]["message"])
                usage = int((data.get("usage") or {}).get("total_tokens", 0))
                return message, usage
            except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as exc:
                if attempt >= self.request.retries:
                    raise LLMError(self._message(exc)) from exc
                delay = min(0.5 * (2**attempt), 4)
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                    try:
                        delay = max(delay, float(exc.response.headers.get("retry-after", 0)))
                    except ValueError:
                        pass
                time.sleep(min(delay, self.request.timeout_seconds))
        raise LLMError("Request failed unexpectedly.")

    def _stream(
        self, endpoint: str, headers: dict[str, str], payload: dict[str, object]
    ) -> Iterator[str]:
        def chunks() -> Iterator[str]:
            for attempt in range(self.request.retries + 1):
                try:
                    with httpx.stream(
                        "POST", endpoint, headers=headers, json=payload,
                        timeout=self.request.timeout_seconds,
                    ) as response:
                        response.raise_for_status()
                        for line in response.iter_lines():
                            if not line.startswith("data:"):
                                continue
                            item = line[5:].strip()
                            if item == "[DONE]":
                                return
                            try:
                                parsed = json.loads(item)
                                content = parsed["choices"][0]["delta"].get("content")
                            except (KeyError, IndexError, ValueError) as exc:
                                raise LLMError("Provider returned an invalid stream chunk.") from exc
                            if content:
                                yield str(content)
                    return
                except httpx.HTTPError as exc:
                    if attempt >= self.request.retries:
                        raise LLMError(self._message(exc)) from exc
                    time.sleep(min(0.5 * (2**attempt), 4))
        return chunks()

    @staticmethod
    def _message(exc: Exception) -> str:
        if isinstance(exc, httpx.HTTPStatusError):
            return f"LLM request failed ({exc.response.status_code}): {exc.response.text[:500]}"
        return f"LLM request failed: {exc}"
