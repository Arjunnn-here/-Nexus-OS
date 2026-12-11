"""OpenAI-compatible LLM adapter for NEXUS OS."""

from __future__ import annotations

import json
import re
import time
import httpx

from ..config import settings


class LLMError(RuntimeError):
    pass


def status() -> dict:
    return {
        "configured": settings.llm_configured,
        "mode": "llm" if settings.llm_configured else "local",
        "model": (
            settings.llm_model
            if settings.llm_configured
            else "deterministic planner"
        ),
        "endpoint": (
            settings.llm_base_url
            if settings.llm_configured
            else ""
        ),
        "note": (
            "Agent findings and proposed patches are produced "
            "by deterministic static analysis. "
            "The model adds planning and narrative only."
            if settings.llm_configured
            else "No LLM key configured. Using deterministic local engine."
        ),
    }


def _post(payload: dict, timeout: float) -> dict:

    url = f"{settings.llm_base_url.rstrip('/')}/chat/completions"

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {settings.llm_api_key}",
    }

    try:
        response = httpx.post(
            url,
            headers=headers,
            json=payload,
            timeout=timeout,
        )

        if response.status_code == 429:
            try: delay = float(response.headers.get("retry-after", "0"))
            except ValueError: delay = 0
            if 0 < delay <= 10:
                time.sleep(delay)
                response = httpx.post(url, headers=headers, json=payload, timeout=timeout)
        response.raise_for_status()

    except httpx.TimeoutException:
        raise LLMError("LLM request timed out.") from None

    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        error_type = "unknown"
        try:
            error = exc.response.json().get("error", {})
            error_type = str(error.get("code") or error.get("type") or "unknown")
            error_type = re.sub(r"[^a-zA-Z0-9_-]", "", error_type)[:80]
        except (ValueError, AttributeError, TypeError):
            pass
        guidance = {413: ". Request too large for provider limits; select a smaller file or reduce context.", 429: ". Provider quota reached; wait for the quota to reset and retry. Check Groq usage and limits."}.get(code, "")
        raise LLMError(f"LLM request rejected with HTTP {code}: {error_type}{guidance}") from None
    except httpx.RequestError:
        raise LLMError(
            "LLM endpoint is unreachable."
        ) from None

    try:
        data = response.json()

        if not isinstance(data, dict):
            raise LLMError("Invalid LLM response envelope.")

        return data

    except ValueError:
        raise LLMError(
            "LLM returned a malformed response."
        ) from None


def _extract_content(data: dict) -> str:

    try:
        content = data["choices"][0]["message"]["content"]

    except (KeyError, IndexError, TypeError):
        raise LLMError(
            "LLM response did not contain a message."
        ) from None

    if not isinstance(content, str) or not content.strip():
        raise LLMError("LLM returned an empty message.")

    return content.strip()


def chat(
    system: str,
    user: str,
    max_tokens: int = 900,
    temperature: float = 0.2,
) -> str:

    if not settings.llm_configured:
        raise LLMError("No LLM configured.")

    payload = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_completion_tokens": max_tokens,
    }

    if settings.llm_model.startswith("openai/gpt-oss-"):
        payload["reasoning_effort"] = "low"
    data = _post(payload, settings.llm_timeout)
    if data.get("choices", [{}])[0].get("finish_reason") == "length":
        raise LLMError("LLM response truncated by token limit.")
    return _extract_content(data)


def chat_json(
    system: str,
    user: str,
    max_tokens: int = 2600,
) -> dict:

    if not settings.llm_configured:
        raise LLMError("No LLM configured.")

    payload = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.15,
        "max_completion_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }

    if settings.llm_model.startswith("openai/gpt-oss-"):
        payload["reasoning_effort"] = "low"
    for attempt in range(2):
        try:
            data = _post(payload, settings.llm_timeout)
            choice = data.get("choices", [{}])[0]
            if choice.get("finish_reason") == "length":
                raise LLMError("LLM response truncated by token limit.")
            content = _extract_content(data)
            fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", content, re.S)
            if fenced:
                content = fenced.group(1)
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise ValueError("Expected object")
            return parsed
        except (ValueError, LLMError) as exc:
            if isinstance(exc, LLMError) and not any(x in str(exc) for x in ("truncated", "empty message", "json_validate_failed", "malformed response")):
                raise
            if attempt:
                raise LLMError("LLM returned invalid or truncated JSON after retry. Request a smaller edit.") from None
            payload["temperature"] = 0.0
            payload["messages"][0]["content"] = system + "\nReturn compact valid JSON only. Prefer small targeted changes; never truncate source."
    raise LLMError("JSON generation failed.")
