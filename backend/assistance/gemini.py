"""Gemini client (Google Generative Language REST API). One bounded call per request; content is never stored
or logged. Key and model come from the environment: GEMINI_API_KEY, GEMINI_MODEL (default gemini-2.5-flash)."""

import base64
import json
import os
import re
import time

import httpx
from django.conf import settings

from .meta_quota import MetaQuotaError, reserve_meta_call

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
MAX_OUTPUT_BYTES = 1024 * 1024


class AIUnavailable(Exception):
    pass


def ai_mode():
    """mock (no provider), or gemini. Any other value behaves as gemini when a key exists."""
    mode = os.environ.get("AINGEL_AI_MODE", "").strip().lower()
    if mode == "mock":
        return "mock"
    return "gemini" if api_key() else "mock"


def api_key():
    return os.environ.get("GEMINI_API_KEY", "").strip()


def model_name():
    return os.environ.get("GEMINI_MODEL", "").strip() or "gemini-2.5-flash"


def fallback_model():
    """Used once when the main model answers 429. GEMINI_FALLBACK_MODEL=off disables it."""
    value = os.environ.get("GEMINI_FALLBACK_MODEL", "").strip()
    return "" if value.lower() == "off" else value or "gemini-2.5-flash-lite"


def clean(text):
    """Drop stray letters from other scripts the model sometimes slips in (e.g. «trazo pul কেনো»)."""
    # Keep Latin letters (accents included), punctuation and symbols; drop other scripts and their marks.
    text = "".join(ch for ch in str(text) if ord(ch) < 0x0370 or 0x1E00 <= ord(ch) <= 0x1EFF or 0x2000 <= ord(ch) <= 0x2BFF)
    return re.sub(r"[ 	]{2,}", " ", text).strip()


def _schema(value):
    """JSON schema → Gemini's OpenAPI subset (no additionalProperties)."""
    if isinstance(value, dict):
        return {k: _schema(v) for k, v in value.items() if k != "additionalProperties"}
    if isinstance(value, list):
        return [_schema(v) for v in value]
    return value


def image_part(image: bytes, mime="image/jpeg"):
    return {"inline_data": {"mime_type": mime, "data": base64.b64encode(image).decode("ascii")}}


def generate(instructions, parts, max_output_tokens=800, web_search=False, functions=None, json_output=False,
             history=None, timeout=45, thinking=0):
    """Returns {text, action, citations, web_searches, model, mode, latency_ms}.

    parts: list of Gemini parts for the current user turn (strings become text parts).
    history: [{"role": "user"|"assistant", "text": str}] previous turns.
    functions: {name: (description, json schema)}; the first call comes back as action.
    """
    # Gemini's purposes, revocation and monetary accounting are not yet integrated
    # with the production consent policy. Guard the provider itself as well as its
    # routes so a newly wired endpoint cannot bypass the release block.
    if settings.PRODUCTION:
        raise AIUnavailable("gemini_unavailable_pending_privacy_review")
    key = api_key()
    if not key:
        raise AIUnavailable("ai_not_configured")
    contents = []
    for turn in history or []:
        contents.append({"role": "model" if turn["role"] == "assistant" else "user", "parts": [{"text": turn["text"]}]})
    contents.append({"role": "user", "parts": [{"text": p} if isinstance(p, str) else p for p in parts]})
    config = {"maxOutputTokens": max_output_tokens, "temperature": 0.6}
    model = model_name()
    if "flash" in model and "2.5" in model:
        config["thinkingConfig"] = {"thinkingBudget": thinking}
    if json_output:
        config["responseMimeType"] = "application/json"
    body = {"contents": contents, "generationConfig": config}
    if instructions:
        body["systemInstruction"] = {"parts": [{"text": instructions}]}
    declarations = [
        {"name": name, "description": description, "parameters": _schema(parameters)}
        for name, (description, parameters) in (functions or {}).items()
    ]
    tools = []
    if declarations:
        tools.append({"functionDeclarations": declarations})
    if web_search:
        tools.append({"google_search": {}})
    started = time.monotonic()
    data = None
    # Some models refuse search + functions together: retry once with functions only.
    attempts = [tools, [t for t in tools if "google_search" not in t]] if (declarations and web_search) else [tools]
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            for i, attempt in enumerate(attempts):
                payload = dict(body)
                if attempt:
                    payload["tools"] = attempt
                if "2.5" not in model and "thinkingConfig" in config:
                    payload["generationConfig"] = {k: v for k, v in config.items() if k != "thinkingConfig"}
                def send():
                    # Every retry is a separate provider call and consumes a reservation.
                    try:
                        reserve_meta_call()
                    except MetaQuotaError as error:
                        raise AIUnavailable(str(error)) from None
                    return client.post(f"{BASE_URL}/{model}:generateContent", headers={"x-goog-api-key": key, "Content-Type": "application/json"}, json=payload)
                response = send()
                if response.status_code in (500, 502, 503, 504):
                    # Gemini is briefly overloaded: one more try after a short pause.
                    time.sleep(1.5)
                    response = send()
                if response.status_code == 429 and any("google_search" in t for t in payload.get("tools", [])):
                    # Search grounding has its own, smaller quota: answer without searching rather than not at all.
                    payload = {k: v for k, v in payload.items() if k != "tools"}
                    rest = [t for t in attempt if "google_search" not in t]
                    if rest:
                        payload["tools"] = rest
                    response = send()
                if response.status_code == 429 and fallback_model() not in ("", model):
                    # The main model's quota ran out (daily on free keys): the lighter model has its own quota,
                    # and stays in use for the rest of this request.
                    model = fallback_model()
                    if "2.5" not in model and "thinkingConfig" in config:
                        payload["generationConfig"] = {k: v for k, v in config.items() if k != "thinkingConfig"}
                    response = send()
                if response.status_code == 400 and i + 1 < len(attempts):
                    continue
                if response.status_code == 429:
                    raise AIUnavailable("ai_rate_limited")
                response.raise_for_status()
                if len(response.content) > MAX_OUTPUT_BYTES:
                    raise AIUnavailable("ai_output_too_large")
                data = response.json()
                break
        candidate = (data.get("candidates") or [{}])[0]
        content_parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in content_parts if isinstance(p.get("text"), str) and not p.get("thought")).strip()
        action = None
        for p in content_parts:
            call = p.get("functionCall")
            if isinstance(call, dict) and call.get("name") in (functions or {}):
                args = call.get("args") or {}
                action = {"name": call["name"], "arguments": args if isinstance(args, dict) else {}}
                break
        grounding = candidate.get("groundingMetadata") or {}
        citations = []
        for chunk in grounding.get("groundingChunks") or []:
            web = chunk.get("web") or {}
            url = web.get("uri")
            if isinstance(url, str) and url.startswith("https://") and len(url) <= 1000 and url not in [c["url"] for c in citations]:
                citations.append({"url": url, "title": str(web.get("title") or url)[:200]})
        searches = len(grounding.get("webSearchQueries") or [])
    except AIUnavailable:
        raise
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, IndexError):
        raise AIUnavailable("ai_unavailable") from None
    if not text and action is None:
        raise AIUnavailable("ai_empty_response")
    return {
        "mode": "gemini",
        "model": model,
        "text": text,
        "action": action,
        "citations": citations[:5],
        "web_searches": searches,
        "latency_ms": round((time.monotonic() - started) * 1000),
    }


def generate_json(instructions, parts, max_output_tokens=1200, thinking=0, timeout=45, attempts=2):
    """generate() with JSON output; one retry when the answer comes back cut or malformed."""
    for attempt in range(attempts):
        result = generate(instructions, parts, max_output_tokens, json_output=True, thinking=thinking, timeout=timeout)
        raw = result["text"].strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            raw = raw[raw.find("\n") + 1:] if "\n" in raw else raw
        try:
            result["json"] = json.loads(raw)
            return result
        except ValueError:
            if attempt + 1 == attempts:
                raise AIUnavailable("ai_output_invalid") from None
