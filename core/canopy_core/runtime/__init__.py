"""Client for a local OpenAI-compatible server (Ollama, llama.cpp, MLX-LM, vLLM).

Standard library only. Nothing here talks to a cloud service: the default
address is Ollama on this machine, and other addresses come from settings.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

DEFAULT_URL = "http://localhost:11434/v1"


class ModelServerError(Exception):
    """The local model server could not be reached or gave a bad answer."""


@dataclass(frozen=True)
class RuntimeConfig:
    base_url: str = DEFAULT_URL
    hands_model: str = "hf.co/prithivMLmods/Holo-3.1-9B-GGUF"
    talker_model: str = "qwen3.5:9b"
    judge_model: str = "qwen3.5:2b"
    coords: str = "norm1000"  # pixel | norm1 | norm1000; Holo and Qwen models use norm1000
    timeout: float = 120.0

    @classmethod
    def from_env(
        cls,
        saved: dict[str, str] | None = None,
        defaults: dict[str, str] | None = None,
        coords_for: Callable[[str], str | None] | None = None,
    ) -> RuntimeConfig:
        """Built-in values, then the profile's defaults, then the app's saved
        settings, then environment variables. Unless set explicitly, the point
        format follows the chosen hands model (`coords_for`)."""
        saved, defaults = saved or {}, defaults or {}

        def pick(key: str, env: str) -> str:
            return os.environ.get(env, saved.get(key, defaults.get(key, getattr(cls, key))))

        hands_model = pick("hands_model", "CANOPY_HANDS_MODEL")
        coords = os.environ.get("CANOPY_HANDS_COORDS") or saved.get("coords")
        if not coords and coords_for is not None:
            coords = coords_for(hands_model)
        coords = coords or defaults.get("coords") or cls.coords
        if coords not in ("pixel", "norm1", "norm1000"):
            coords = cls.coords
        return cls(
            base_url=pick("base_url", "CANOPY_LLM_URL"),
            hands_model=hands_model,
            talker_model=pick("talker_model", "CANOPY_TALKER_MODEL"),
            judge_model=pick("judge_model", "CANOPY_JUDGE_MODEL"),
            coords=coords,
        )

    def with_settings(self, values: dict[str, str]) -> RuntimeConfig:
        return replace(self, **{k: v for k, v in values.items() if hasattr(self, k)})


def served_models(base_url: str, timeout: float = 3.0) -> list[str] | None:
    """Names the model server offers (GET /models), or None when it does not answer."""
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/models", timeout=timeout) as r:
            reply = json.load(r)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
        return None
    data = reply.get("data") if isinstance(reply, dict) else None
    if not isinstance(data, list):
        return None
    return [m["id"] for m in data if isinstance(m, dict) and isinstance(m.get("id"), str)]


def is_served(name: str, served: list[str]) -> bool:
    """Ollama lists "name:latest" for a model pulled as "name"."""
    return name in served or (":" not in name and name + ":latest" in served)


class ChatClient:
    def __init__(self, base_url: str, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def chat(
        self,
        model: str,
        messages: list[dict[str, Any]],
        max_tokens: int = 256,
        temperature: float = 0.0,
    ) -> str:
        body = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            # Qwen-based models think out loud by default, which costs seconds per
            # step and can use up max_tokens before the answer. Ollama and vLLM
            # read this field; servers that do not know it ignore it.
            "reasoning_effort": "none",
        }
        request = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                reply = json.load(response)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ModelServerError(f"no answer from {self.base_url}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ModelServerError("the model server sent something that is not JSON") from exc
        try:
            content = reply["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelServerError("the model server sent an unexpected answer") from exc
        return strip_thinking(content)


def strip_thinking(text: str) -> str:
    """Drop a <think>...</think> block that some servers leave in the answer."""
    start = text.find("<think>")
    if start == -1:
        end = text.find("</think>")  # the opening tag was in the prompt template
        return text[end + len("</think>") :].lstrip() if end != -1 else text
    end = text.find("</think>", start)
    if end == -1:
        return text[:start].rstrip()  # cut off mid-thought: nothing usable after it
    return (text[:start] + text[end + len("</think>") :]).strip()
