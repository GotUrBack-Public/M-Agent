"""Async client for a local Ollama server.

Only the endpoints M-Agent needs: health, list local models, chat (optionally
JSON-constrained) and pull. Everything stays on the configured base_url, which
defaults to http://localhost:11434 — no data leaves the host.
"""
from __future__ import annotations

import json
from typing import Any

import httpx


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, base_url: str, model: str, timeout: float = 180.0,
                 temperature: float = 0.2, keep_alive: str = "10m"):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.temperature = temperature
        self.keep_alive = keep_alive

    # -- health / models ------------------------------------------------
    async def health(self) -> dict:
        """Return {'ok': bool, 'detail': str, 'models': [...]} for the dashboard."""
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                data = resp.json()
            models = [m.get("name", "") for m in data.get("models", [])]
            return {"ok": True, "detail": "connected", "models": models,
                    "base_url": self.base_url, "model": self.model}
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            return {"ok": False, "detail": f"{type(exc).__name__}: {exc}",
                    "models": [], "base_url": self.base_url, "model": self.model}

    async def list_models(self) -> list[str]:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{self.base_url}/api/tags")
            resp.raise_for_status()
            data = resp.json()
        return [m.get("name", "") for m in data.get("models", [])]

    # -- chat -----------------------------------------------------------
    async def chat(self, messages: list[dict], *, model: str | None = None,
                   format_json: bool = False, temperature: float | None = None,
                   options: dict | None = None) -> str:
        """Single-shot chat completion; returns the assistant message content."""
        payload: dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {"temperature": self.temperature if temperature is None else temperature,
                        **(options or {})},
        }
        if format_json:
            payload["format"] = "json"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(f"{self.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPError as exc:
            raise OllamaError(f"chat request failed: {exc}") from exc
        return (data.get("message") or {}).get("content", "")

    async def chat_json(self, messages: list[dict], *, model: str | None = None,
                        temperature: float | None = None) -> dict:
        """Chat constrained to JSON output; parse and return the object.

        Local models occasionally wrap JSON in prose or fences; we recover the
        first well-formed object rather than failing the whole run.
        """
        raw = await self.chat(messages, model=model, format_json=True,
                              temperature=temperature)
        return _extract_json(raw)

    # -- pull -----------------------------------------------------------
    async def pull(self, name: str):
        """Stream pull progress lines (async generator of dicts)."""
        payload = {"model": name, "stream": True}
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream("POST", f"{self.base_url}/api/pull",
                                     json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue


def _extract_json(raw: str) -> dict:
    raw = (raw or "").strip()
    if not raw:
        raise OllamaError("model returned an empty response")
    # fast path
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    # strip markdown fences
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
    # recover the first balanced {...}
    start = raw.find("{")
    if start != -1:
        depth = 0
        for i in range(start, len(raw)):
            if raw[i] == "{":
                depth += 1
            elif raw[i] == "}":
                depth -= 1
                if depth == 0:
                    chunk = raw[start:i + 1]
                    try:
                        obj = json.loads(chunk)
                        if isinstance(obj, dict):
                            return obj
                    except json.JSONDecodeError:
                        break
    raise OllamaError("could not parse JSON from model response")


def client_from_config(cfg) -> OllamaClient:
    o = cfg.section("ollama")
    return OllamaClient(
        base_url=o.get("base_url", "http://localhost:11434"),
        model=o.get("model", "llama3.1:8b"),
        timeout=float(o.get("timeout_seconds", 180)),
        temperature=float(o.get("temperature", 0.2)),
        keep_alive=str(o.get("keep_alive", "10m")),
    )
