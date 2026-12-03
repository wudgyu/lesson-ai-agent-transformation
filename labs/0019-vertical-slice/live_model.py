"""Optional adapter for any OpenAI-compatible Chat Completions endpoint.

The lab's tests and default demo stay offline.  Live mode is for the moment
when you want to see a real model try the same contract:

    export LLM_API_KEY=...
    export LLM_BASE_URL=https://api.example.com/v1
    export LLM_MODEL=...
    python3 -m pip install openai
    python3 vertical_cli.py live --case C01

The adapter maps provider responses into the same ModelTurn used by the fake
model.  It does not add retries, streaming or provider-specific quirks; those
belong to Lesson 0017's serving layer, not to the agent loop.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from protocol import ModelTurn, ToolCall


class MissingLiveConfig(RuntimeError):
    """Raised when live mode is requested without credentials or SDK."""


class OpenAIChatModel:
    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: Optional[str] = None,
        temperature: float = 0.0,
        client: Any = None,
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url
        self.temperature = temperature
        self._client = client

    @classmethod
    def from_env(cls, temperature: float = 0.0) -> "OpenAIChatModel":
        api_key = os.environ.get("LLM_API_KEY", "").strip()
        model = os.environ.get("LLM_MODEL", "").strip()
        base_url = os.environ.get("LLM_BASE_URL", "").strip() or None
        if not api_key or not model:
            raise MissingLiveConfig(
                "live mode needs LLM_API_KEY and LLM_MODEL (LLM_BASE_URL is optional)"
            )
        return cls(model=model, api_key=api_key, base_url=base_url, temperature=temperature)

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise MissingLiveConfig(
                "live mode needs the openai package: python3 -m pip install openai"
            ) from exc
        kwargs: Dict[str, Any] = {"api_key": self.api_key}
        if self.base_url:
            kwargs["base_url"] = self.base_url
        self._client = OpenAI(**kwargs)
        return self._client

    def complete(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> ModelTurn:
        client = self._get_client()
        response = client.chat.completions.create(
            model=self.model,
            messages=messages,
            tools=tools,
            temperature=self.temperature,
        )
        choice = response.choices[0]
        message = choice.message
        tool_calls: List[ToolCall] = []
        for index, call in enumerate(getattr(message, "tool_calls", None) or []):
            function = getattr(call, "function", None)
            name = getattr(function, "name", "") if function is not None else ""
            raw = getattr(function, "arguments", "") if function is not None else ""
            if not isinstance(raw, str):
                raw = json.dumps(raw, ensure_ascii=False)
            parse_error = ""
            arguments: Optional[Dict[str, Any]] = None
            try:
                value = json.loads(raw or "{}")
                if isinstance(value, dict):
                    arguments = value
                else:
                    parse_error = "arguments must decode to a JSON object"
            except Exception as exc:
                parse_error = "invalid JSON arguments: %s" % exc
            tool_calls.append(
                ToolCall(
                    id=str(getattr(call, "id", "") or "call_%d" % index),
                    name=str(name),
                    arguments=arguments,
                    raw_arguments=raw,
                    parse_error=parse_error,
                )
            )

        usage = getattr(response, "usage", None)
        if isinstance(usage, dict):
            prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
            completion_tokens = int(usage.get("completion_tokens", 0) or 0)
        else:
            prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
            completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        return ModelTurn(
            content=getattr(message, "content", None),
            tool_calls=tool_calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            finish_reason=str(getattr(choice, "finish_reason", "") or ""),
        )
