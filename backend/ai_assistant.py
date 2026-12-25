"""
Centralized LLM integration layer for EduMate AI.

Supports Google Gemini and OpenAI APIs using environment variables, with automatic
provider detection, robust JSON parsing, graceful error handling, and a Safe Demo Mode
when no API key is configured. API keys are never exposed to the frontend.
"""

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple
import requests


class AIProviderError(RuntimeError):
    """Raised when a configured live AI provider fails to generate a valid response."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _clean_env(name: str, default: str = "") -> str:
    val = os.environ.get(name, default)
    return val.strip() if isinstance(val, str) else default


def get_ai_config() -> Dict[str, Any]:
    """Inspect environment variables to determine active LLM provider without exposing keys."""
    provider_pref = _clean_env("AI_PROVIDER", "auto").lower()
    gemini_key = _clean_env("GEMINI_API_KEY")
    openai_key = _clean_env("OPENAI_API_KEY")
    gemini_model = _clean_env("GEMINI_MODEL", "gemini-3.5-flash-lite")
    openai_model = _clean_env("OPENAI_MODEL", "gpt-4o-mini")

    active_provider = None
    active_model = None

    if provider_pref == "gemini" and gemini_key:
        active_provider = "gemini"
        active_model = gemini_model
    elif provider_pref == "openai" and openai_key:
        active_provider = "openai"
        active_model = openai_model
    elif provider_pref == "auto":
        if gemini_key:
            active_provider = "gemini"
            active_model = gemini_model
        elif openai_key:
            active_provider = "openai"
            active_model = openai_model

    configured = active_provider is not None
    if configured:
        message = f"Live AI connected ({active_provider.title()} • {active_model})."
    else:
        message = (
            "Safe Demo Mode active: No GEMINI_API_KEY or OPENAI_API_KEY found in environment. "
            "Add your key to .env to enable live LLM responses."
        )

    return {
        "configured": configured,
        "demo_mode": not configured,
        "provider": active_provider or "demo",
        "model": active_model or "edumate-smart-demo",
        "message": message,
    }


def _extract_json_object(raw_text: str) -> Dict[str, Any]:
    """Extract and parse a JSON object from raw LLM text output."""
    text = raw_text.strip()
    # Strip outer markdown code fence only when the whole response is fenced JSON
    if text.startswith("```"):
        fence_match = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", text, re.IGNORECASE)
        if fence_match:
            text = fence_match.group(1).strip()

    # Direct parse attempt (strict=False tolerates unescaped newlines/tabs inside strings)
    for candidate in (text,):
        try:
            parsed = json.loads(candidate, strict=False)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    # Fallback: locate outermost braces
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = text[start : end + 1]
        parsed = json.loads(candidate, strict=False)
        if isinstance(parsed, dict):
            return parsed

    raise ValueError("Model response did not contain a valid JSON object.")


def _extract_api_error_message(resp: requests.Response) -> str:
    """Pull a concise human-readable error message from a Gemini/OpenAI HTTP error body."""
    try:
        err_json = resp.json()
        err_obj = err_json.get("error")
        if isinstance(err_obj, dict) and err_obj.get("message"):
            return str(err_obj["message"]).strip()
        if isinstance(err_obj, str) and err_obj.strip():
            return err_obj.strip()
    except ValueError:
        pass
    return (resp.text or "").strip()[:240]


def _build_gemini_contents(
    user_prompt: str, messages: Optional[List[Dict[str, str]]] = None
) -> List[Dict[str, Any]]:
    """
    Build a valid Gemini multi-turn `contents` array:
    - Converts assistant -> model and user -> user
    - Drops any leading model turn so conversation always starts with user
    - Merges consecutive same-role messages so roles strictly alternate
    """
    raw_turns: List[Tuple[str, str]] = []
    if messages:
        for msg in messages:
            role_raw = str(msg.get("role") or "user").lower()
            role = "model" if role_raw in ("assistant", "model") else "user"
            text = str(msg.get("content") or "").strip()
            if text:
                raw_turns.append((role, text))

    if user_prompt.strip():
        raw_turns.append(("user", user_prompt.strip()))

    # Gemini requires the first turn to be from the user
    while raw_turns and raw_turns[0][0] != "user":
        raw_turns.pop(0)

    contents: List[Dict[str, Any]] = []
    for role, text in raw_turns:
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"][0]["text"] += f"\n\n{text}"
        else:
            contents.append({"role": role, "parts": [{"text": text}]})

    return contents


GEMINI_FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
    "gemini-2.0-flash",
]


def _call_gemini(
    system_prompt: str,
    user_prompt: str,
    model: str,
    api_key: str,
    temperature: float,
    messages: Optional[List[Dict[str, str]]] = None,
    allow_raw_text_fallback: bool = False,
) -> Dict[str, Any]:
    contents = _build_gemini_contents(user_prompt, messages)
    if not contents:
        raise AIProviderError("Cannot send an empty prompt to Gemini AI.", status_code=400)

    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": "application/json",
        },
    }

    candidates_to_try = [model] + [m for m in GEMINI_FALLBACK_MODELS if m != model]
    last_err: Optional[AIProviderError] = None

    for candidate_model in candidates_to_try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate_model}:generateContent"
        resp = requests.post(
            url,
            params={"key": api_key},
            json=payload,
            timeout=60,
        )

        if resp.status_code in (404, 503):
            detail = _extract_api_error_message(resp)
            last_err = AIProviderError(
                f"Gemini model '{candidate_model}' is unavailable ({resp.status_code}): {detail}",
                status_code=503 if resp.status_code == 503 else 502,
            )
            continue

        if resp.status_code == 429:
            detail = _extract_api_error_message(resp)
            raise AIProviderError(
                f"Gemini API rate limit or quota exceeded. Please wait a moment and try again. ({detail})",
                status_code=429,
            )

        if resp.status_code in (401, 403):
            raise AIProviderError(
                "Gemini API authentication failed. Please verify GEMINI_API_KEY in your .env file.",
                status_code=502,
            )

        if resp.status_code >= 400:
            detail = _extract_api_error_message(resp)
            detail_lower = detail.lower()
            if "api key" in detail_lower or "api_key" in detail_lower:
                raise AIProviderError(
                    "Invalid Gemini API key. Please check GEMINI_API_KEY in your .env file.",
                    status_code=502,
                )
            if "model" in detail_lower and ("not found" in detail_lower or "not supported" in detail_lower):
                last_err = AIProviderError(
                    f"Gemini model '{candidate_model}' is not supported ({resp.status_code}): {detail}",
                    status_code=502,
                )
                continue
            raise AIProviderError(
                f"Gemini API error ({resp.status_code}): {detail}",
                status_code=502,
            )

        try:
            data = resp.json()
        except ValueError as exc:
            raise AIProviderError(f"Gemini API returned invalid JSON ({exc}).", status_code=502)

        candidates = data.get("candidates") or []
        if not candidates:
            block_reason = (data.get("promptFeedback") or {}).get("blockReason")
            if block_reason:
                raise AIProviderError(
                    f"Gemini could not answer this prompt (reason: {block_reason}). Please rephrase your question.",
                    status_code=400,
                )
            raise AIProviderError("Gemini API returned no response candidates. Please try again.", status_code=502)

        parts = candidates[0].get("content", {}).get("parts", [])
        raw_text = "".join(p.get("text", "") for p in parts).strip()
        if not raw_text:
            raise AIProviderError("Gemini API returned an empty response. Please try again.", status_code=502)

        try:
            return _extract_json_object(raw_text)
        except (ValueError, json.JSONDecodeError) as exc:
            if allow_raw_text_fallback:
                return {"_raw_text": raw_text}
            raise AIProviderError(
                f"Gemini returned an unexpected response format ({exc}). Please try again.",
                status_code=502,
            )

    raise last_err or AIProviderError(
        "All configured Gemini models failed to respond. Please check GEMINI_MODEL in your .env file.",
        status_code=503,
    )


def _call_openai(
    system_prompt: str,
    user_prompt: str,
    model: str,
    api_key: str,
    temperature: float,
    messages: Optional[List[Dict[str, str]]] = None,
    allow_raw_text_fallback: bool = False,
) -> Dict[str, Any]:
    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    chat_messages = [{"role": "system", "content": system_prompt}]
    if messages:
        for msg in messages:
            role = "assistant" if msg.get("role") == "assistant" else "user"
            text = str(msg.get("content") or "").strip()
            if text:
                chat_messages.append({"role": role, "content": text})
    if user_prompt.strip():
        chat_messages.append({"role": "user", "content": user_prompt})

    payload = {
        "model": model,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
        "messages": chat_messages,
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=60)
    if resp.status_code == 429:
        detail = _extract_api_error_message(resp)
        raise AIProviderError(
            f"OpenAI API rate limit exceeded. Please wait a moment and try again. ({detail})",
            status_code=429,
        )
    if resp.status_code in (401, 403):
        raise AIProviderError(
            "OpenAI API authentication failed. Please verify OPENAI_API_KEY in your .env file.",
            status_code=502,
        )
    if resp.status_code >= 400:
        detail = _extract_api_error_message(resp)
        raise AIProviderError(f"OpenAI API error ({resp.status_code}): {detail}", status_code=502)

    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise AIProviderError("OpenAI API returned no choices.", status_code=502)

    raw_text = (choices[0].get("message", {}).get("content", "") or "").strip()
    if not raw_text:
        raise AIProviderError("OpenAI API returned empty content.", status_code=502)

    try:
        return _extract_json_object(raw_text)
    except (ValueError, json.JSONDecodeError) as exc:
        if allow_raw_text_fallback:
            return {"_raw_text": raw_text}
        raise AIProviderError(
            f"OpenAI returned an unexpected response format ({exc}).",
            status_code=502,
        )


def call_llm_json(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.4,
    messages: Optional[List[Dict[str, str]]] = None,
    allow_demo_on_error: bool = True,
    allow_raw_text_fallback: bool = False,
) -> Tuple[Optional[Dict[str, Any]], bool, Optional[str]]:
    """
    Call the configured LLM provider and return (json_dict, used_demo_mode, error_note).

    Supports optional multi-turn `messages` list of {"role": "user"|"assistant", "content": "..."}.
    If no API key is configured, immediately returns (None, True, config_message) so the
    caller can handle Safe Demo Mode without raising an exception.
    When `allow_demo_on_error` is False and a live provider IS configured, runtime errors
    raise `AIProviderError` instead of silently falling back to demo/hardcoded answers.
    """
    cfg = get_ai_config()
    if not cfg["configured"]:
        return None, True, cfg["message"]

    provider = cfg["provider"]
    model = cfg["model"]

    try:
        if provider == "gemini":
            result = _call_gemini(
                system_prompt,
                user_prompt,
                model,
                _clean_env("GEMINI_API_KEY"),
                temperature,
                messages=messages,
                allow_raw_text_fallback=allow_raw_text_fallback,
            )
            return result, False, None
        elif provider == "openai":
            result = _call_openai(
                system_prompt,
                user_prompt,
                model,
                _clean_env("OPENAI_API_KEY"),
                temperature,
                messages=messages,
                allow_raw_text_fallback=allow_raw_text_fallback,
            )
            return result, False, None
    except AIProviderError as exc:
        if not allow_demo_on_error:
            raise
        return None, True, f"{exc.message} Showing Safe Demo Mode response."
    except requests.Timeout:
        msg = "The AI service timed out while generating your answer. Please try again."
        if not allow_demo_on_error:
            raise AIProviderError(msg, status_code=504)
        return None, True, f"{msg} Showing Safe Demo Mode response."
    except requests.RequestException as exc:
        msg = f"Unable to connect to the AI provider ({exc}). Please check your internet connection and try again."
        if not allow_demo_on_error:
            raise AIProviderError(msg, status_code=503)
        return None, True, f"{msg} Showing Safe Demo Mode response."
    except Exception as exc:
        msg = f"AI provider error: {exc}"
        if not allow_demo_on_error:
            raise AIProviderError(msg, status_code=502)
        return None, True, f"{msg} Showing Safe Demo Mode response."

    return None, True, "No supported AI provider configured."
