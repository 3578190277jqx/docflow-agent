"""Tiered VLM fallback client supporting Ollama vision models and OpenAI-compatible APIs.

Design invariants:
- Loopback/private endpoints always bypass system HTTP proxies (trust_env=False)
  to prevent local proxy tunnels from returning 502 on Ollama requests.
- Strictly enforces JSON output and never mutates business state directly.
- Graceful fallback on network/timeout errors: returns an explicit error record
  so deterministic rules keep the document in HITL review rather than hallucinating.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import os
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx


@dataclass
class VlmConfig:
    provider: str  # "none" | "ollama" | "openai_compat"
    base_url: str
    model: str
    api_key: str
    timeout_s: float = 30.0

    @classmethod
    def from_env(cls) -> VlmConfig:
        provider = os.getenv("DOCFLOW_VLM_PROVIDER", "none").strip().lower()
        base_url = os.getenv("DOCFLOW_VLM_BASE_URL", "").strip()
        model = os.getenv("DOCFLOW_VLM_MODEL", "").strip()
        api_key = os.getenv("DOCFLOW_VLM_API_KEY", "").strip()
        timeout_s = float(os.getenv("DOCFLOW_VLM_TIMEOUT_S", "30"))

        if provider == "none" and api_key:
            provider = "openai_compat"
        if provider == "ollama" and not base_url:
            base_url = "http://127.0.0.1:11434"
        if provider == "ollama" and not model:
            model = "qwen2.5vl:7b"
        if provider == "openai_compat" and not base_url:
            base_url = "https://api.openai.com/v1"
        if provider == "openai_compat" and not model:
            model = "gpt-4o-mini"

        return cls(
            provider=provider,
            base_url=base_url.rstrip("/"),
            model=model,
            api_key=api_key,
            timeout_s=timeout_s,
        )

    @property
    def enabled(self) -> bool:
        if self.provider == "ollama":
            return bool(self.base_url and self.model)
        if self.provider == "openai_compat":
            return bool(self.base_url and self.model and self.api_key)
        return False


def is_local_endpoint(url: str) -> bool:
    host = (urlparse(url).hostname or "").strip().lower()
    if host in {"localhost", "host.docker.internal"}:
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return False


@dataclass
class VlmExtractionResult:
    ok: bool
    values: dict[str, str]
    tokens_used: int
    latency_ms: float
    error: str | None = None


def extract_fields_with_vlm(
    image_png_bytes: bytes,
    target_fields: list[tuple[str, str]],
    config: VlmConfig | None = None,
    transport: httpx.BaseTransport | None = None,
) -> VlmExtractionResult:
    cfg = config or VlmConfig.from_env()
    if not cfg.enabled or not target_fields:
        return VlmExtractionResult(ok=False, values={}, tokens_used=0, latency_ms=0.0, error="vlm_disabled")

    b64_img = base64.b64encode(image_png_bytes).decode("ascii")
    schema_props = {k: {"type": "string", "description": label} for k, label in target_fields}
    field_list = ", ".join(f"{k} ({label})" for k, label in target_fields)
    prompt = (
        "Extract ONLY the requested document fields from this image. "
        "Return a strict JSON object with the exact keys below. "
        "If a field is unreadable or absent, return an empty string. Do not guess.\n"
        f"Fields: {field_list}"
    )

    t0 = time.perf_counter()
    trust_env = not is_local_endpoint(cfg.base_url)
    try:
        with httpx.Client(timeout=cfg.timeout_s, trust_env=trust_env, transport=transport) as client:
            if cfg.provider == "ollama":
                payload: dict[str, Any] = {
                    "model": cfg.model,
                    "stream": False,
                    "format": {
                        "type": "object",
                        "properties": schema_props,
                        "required": [k for k, _ in target_fields],
                    },
                    "messages": [
                        {
                            "role": "user",
                            "content": prompt,
                            "images": [b64_img],
                        }
                    ],
                }
                resp = client.post(f"{cfg.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                data = resp.json()
                raw_text = data.get("message", {}).get("content", "{}")
                tokens = int(data.get("prompt_eval_count", 0)) + int(data.get("eval_count", 0))
            else:
                headers = {"Authorization": f"Bearer {cfg.api_key}"}
                payload = {
                    "model": cfg.model,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {
                                    "type": "image_url",
                                    "image_url": {"url": f"data:image/png;base64,{b64_img}"},
                                },
                            ],
                        }
                    ],
                }
                resp = client.post(f"{cfg.base_url}/chat/completions", headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
                raw_text = data["choices"][0]["message"]["content"]
                usage = data.get("usage", {})
                tokens = int(usage.get("total_tokens", 0))

        parsed = json.loads(raw_text)
        if not isinstance(parsed, dict):
            raise ValueError("VLM response is not a JSON object")
        allowed_keys = {k for k, _ in target_fields}
        clean_values = {
            k: str(v).strip()
            for k, v in parsed.items()
            if k in allowed_keys and v is not None and str(v).strip() != ""
        }
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        return VlmExtractionResult(
            ok=True,
            values=clean_values,
            tokens_used=tokens or len(target_fields) * 180,
            latency_ms=elapsed_ms,
        )
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        return VlmExtractionResult(
            ok=False,
            values={},
            tokens_used=0,
            latency_ms=elapsed_ms,
            error=f"{type(exc).__name__}: {exc or 'request failed'}",
        )


def test_vlm_connection(
    config: VlmConfig,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Probe runtime BYOK VLM connectivity without persisting credentials."""
    if config.provider == "none":
        return {
            "ok": False,
            "provider": "none",
            "latency_ms": 0.0,
            "message": "VLM routing disabled (PyMuPDF + RapidOCR active).",
        }

    t0 = time.perf_counter()
    trust_env = not is_local_endpoint(config.base_url)
    try:
        with httpx.Client(timeout=5.0, trust_env=trust_env, transport=transport) as client:
            if config.provider == "ollama":
                resp = client.get(f"{config.base_url}/api/tags")
                resp.raise_for_status()
                data = resp.json()
                models = [
                    str(m.get("name", ""))
                    for m in data.get("models", [])[:12]
                    if isinstance(m, dict) and m.get("name")
                ]
                elapsed = round((time.perf_counter() - t0) * 1000, 2)
                return {
                    "ok": True,
                    "provider": "ollama",
                    "model": config.model,
                    "models": models,
                    "latency_ms": elapsed,
                }

            api_key = config.api_key or os.getenv("DOCFLOW_VLM_API_KEY", "").strip()
            if not api_key:
                return {
                    "ok": False,
                    "provider": "openai_compat",
                    "latency_ms": 0.0,
                    "error": "API key required (pass api_key or set DOCFLOW_VLM_API_KEY).",
                }
            resp = client.get(
                f"{config.base_url}/models",
                headers={"Authorization": f"Bearer {api_key}"},
            )
            resp.raise_for_status()
            elapsed = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "ok": True,
                "provider": "openai_compat",
                "model": config.model,
                "latency_ms": elapsed,
            }
    except (httpx.HTTPError, ValueError) as exc:
        elapsed = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "ok": False,
            "provider": config.provider,
            "latency_ms": elapsed,
            "error": f"{type(exc).__name__}: {exc}",
        }
