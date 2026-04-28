"""LLM call helpers — non-streaming, retrying, and streaming with tool calls."""

from __future__ import annotations

import json
import time
from typing import Generator, List, Optional

import requests


def call_llm(
    api_key: str,
    base_url: str,
    model: str,
    messages: List[dict],
    tools: Optional[list] = None,
    temperature: float = 0.3,
    timeout: int = 120,
    max_tokens: Optional[int] = None,
) -> dict:
    """Non-streaming chat completion."""
    if not api_key:
        raise ValueError("OPENAI_API_KEY is not set")

    payload: dict = {"model": model, "messages": messages, "temperature": temperature}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    if max_tokens:
        payload["max_tokens"] = max_tokens

    resp = requests.post(
        f"{base_url}/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=(30, timeout),
    )
    if resp.status_code != 200:
        raise RuntimeError(f"{model} API {resp.status_code}: {resp.text[:300]}")
    return resp.json()


def call_llm_with_retry(
    api_key: str,
    base_url: str,
    model: str,
    messages: List[dict],
    tools: Optional[list] = None,
    temperature: float = 0.3,
    timeout: int = 120,
    max_tokens: Optional[int] = None,
    max_retries: int = 3,
) -> dict:
    """call_llm with exponential backoff. Re-raises 4xx immediately."""
    last_exc: Exception = RuntimeError("No attempts made")
    for attempt in range(max_retries + 1):
        try:
            return call_llm(
                api_key, base_url, model, messages, tools, temperature, timeout, max_tokens
            )
        except (
            requests.Timeout,
            requests.ConnectionError,
            requests.exceptions.ChunkedEncodingError,
        ) as exc:
            last_exc = exc
        except RuntimeError as exc:
            msg = str(exc)
            if any(f" {code}:" in msg for code in ("400", "401", "403", "404", "422")):
                raise
            last_exc = exc
        except Exception as exc:
            last_exc = exc

        if attempt < max_retries:
            time.sleep(2 ** attempt)

    raise last_exc


def stream_llm_with_tools(
    api_key: str,
    base_url: str,
    model: str,
    messages: List[dict],
    tools: Optional[list] = None,
    temperature: float = 0.3,
    max_tokens: int = 16000,
    timeout: int = 300,
) -> Generator[tuple, None, None]:
    """Streaming chat completion with optional tool calling.

    Yields tuples ('text', str) or ('tool_call', delta_dict). Caller
    assembles tool-call fragments by `index`.
    """
    if not api_key:
        yield ("text", "[error] OPENAI_API_KEY is not set")
        return

    payload: dict = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    resp = requests.post(
        f"{base_url}/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        stream=True,
        timeout=(30, timeout),
    )
    if resp.status_code != 200:
        yield ("text", f"[error] LLM stream {resp.status_code}: {resp.text[:200]}")
        return

    for line in resp.iter_lines():
        if not line:
            continue
        line_str = line.decode("utf-8", errors="replace")
        if not line_str.startswith("data: "):
            continue
        data_str = line_str[6:]
        if data_str.strip() == "[DONE]":
            break
        try:
            chunk = json.loads(data_str)
        except json.JSONDecodeError:
            continue
        choices = chunk.get("choices", [])
        if not choices:
            continue
        delta = choices[0].get("delta", {})

        content = delta.get("content")
        if content:
            yield ("text", content)

        for tc in delta.get("tool_calls", []) or []:
            yield ("tool_call", tc)


def strip_code_fences(text: str) -> str:
    """Remove ```json ... ``` wrappers from LLM output."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        if lines[-1].strip() == "```":
            lines = lines[1:-1]
        else:
            lines = lines[1:]
        text = "\n".join(lines)
    return text
