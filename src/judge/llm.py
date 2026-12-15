"""Gemini 호출. 응답 형식은 responseSchema로 강제하고 pydantic으로 한 번 더 검증한다."""

from __future__ import annotations

import json
import os
import time

import httpx
from pydantic import BaseModel, ValidationError

from .schema import CallLog

BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_MODEL = "gemini-3.8-flash"
# 백만 토큰당 달러 (입력, 출력). 출력에는 생각 토큰이 포함된다. 2026-12 기준
PRICE = {"gemini-3.8-flash": (0.75, 3.75), "gemini-3.1-flash-lite": (0.25, 1.50)}


class LLMError(Exception):
    def __init__(self, message: str, log: CallLog | None = None):
        super().__init__(message)
        self.log = log


def model_name() -> str:
    return os.environ.get("GEMINI_MODEL", DEFAULT_MODEL)


def to_gemini_schema(model: type[BaseModel]) -> dict:
    """pydantic JSON 스키마에서 $ref를 풀고 Gemini가 받지 않는 키를 뺀다."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def walk(node):
        if isinstance(node, list):
            return [walk(x) for x in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return walk(defs[node["$ref"].split("/")[-1]])
        return {k: walk(v) for k, v in node.items() if k not in ("title", "default")}

    return walk(schema)


def call_json[T: BaseModel](
    name: str, system: str, user: str, out: type[T], max_tokens: int = 8192
) -> tuple[T, CallLog]:
    """실패하면 한 번만 다시 부른다. 두 번 다 실패하면 LLMError."""
    if os.environ.get("PAID_API_OK") != "1":
        raise LLMError("유료 API 호출이 꺼져 있습니다. PAID_API_OK=1로 켜세요.")
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise LLMError("GEMINI_API_KEY가 없습니다.")

    model = model_name()
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": to_gemini_schema(out),
            "temperature": 0,
            "maxOutputTokens": max_tokens,
        },
    }
    started = time.monotonic()
    usage: dict = {}
    error = ""
    for attempt in (1, 2):
        try:
            res = httpx.post(
                f"{BASE}/{model}:generateContent",
                headers={"x-goog-api-key": key},
                json=body,
                timeout=120,
            )
            if res.status_code != 200:
                error = f"HTTP {res.status_code}: {res.text[:200]}"
                continue
            data = res.json()
            usage = data.get("usageMetadata", {})
            cand = (data.get("candidates") or [{}])[0]
            if cand.get("finishReason") == "MAX_TOKENS":
                body["generationConfig"]["maxOutputTokens"] = max_tokens * 2
                error = "출력이 잘림(MAX_TOKENS)"
                continue
            parts = cand.get("content", {}).get("parts", [])
            text = next((p["text"] for p in parts if "text" in p and not p.get("thought")), "")
            parsed = out.model_validate(json.loads(text))
            return parsed, _log(name, model, True, attempt, started, usage)
        except (httpx.HTTPError, json.JSONDecodeError, ValidationError) as e:
            error = f"{type(e).__name__}: {str(e)[:200]}"
    log = _log(name, model, False, 2, started, usage, error)
    raise LLMError(f"{name} 호출 실패: {error}", log)


def _log(name, model, ok, attempts, started, usage, error=None) -> CallLog:
    tok_in = usage.get("promptTokenCount", 0)
    tok_out = usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0)
    price_in, price_out = PRICE.get(model, (0.0, 0.0))
    return CallLog(
        cost_usd=(tok_in * price_in + tok_out * price_out) / 1_000_000,
        name=name,
        model=model,
        ok=ok,
        attempts=attempts,
        latency_ms=int((time.monotonic() - started) * 1000),
        input_tokens=usage.get("promptTokenCount", 0),
        output_tokens=usage.get("candidatesTokenCount", 0),
        thought_tokens=usage.get("thoughtsTokenCount", 0),
        error=error,
    )
