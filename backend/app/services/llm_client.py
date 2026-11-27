"""
Shared LLM client: one OpenAI-compatible client for every LLM call.

Switch provider in .env, no code changes:
  LLM_PROVIDER=groq      (default) Groq cloud, needs GROQ_API_KEY
  LLM_PROVIDER=ollama    local Ollama at http://localhost:11434/v1, no key
  LLM_PROVIDER=opencode-go  OpenCode Go gateway, needs OPENCODE_GO_API_KEY
                         (Go is meant for coding agents; keep volumes modest)
  LLM_BASE_URL=...       override the endpoint for either provider
  LLM_MODEL=...          e.g. qwen/qwen3.8-27b (Groq) or qwen3:4b (Ollama)
  LLM_API_KEY=...        generic key override (any provider)

All callers should use chat_json(). It parses and validates the reply, retries
with the error fed back to the model, and appends a CallRecord to CALL_LOG so
the eval script can compute C1 (first-try valid rate) and C2 (latency).
"""
import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, TypeVar

from openai import OpenAI

logger = logging.getLogger(__name__)

T = TypeVar("T")

_DEFAULT_BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "ollama": "http://localhost:11434/v1",
    "opencode-go": "https://opencode.ai/inference/go/openai/v1",
}
_DEFAULT_MODELS = {
    "groq": "qwen/qwen3.8-27b",
    "ollama": "qwen3:4b",
    "opencode-go": "deepseek-v4.1-flash",
}
# Provider-specific key env vars, checked after the generic LLM_API_KEY.
_KEY_ENV_VARS = {
    "groq": ("GROQ_API_KEY",),
    "opencode-go": ("OPENCODE_GO_API_KEY", "OPENCODE_API_KEY"),
}
_USER_AGENT = "swipe-to-discover/0.1 (research prototype)"

LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "groq").lower()
LLM_BASE_URL = os.environ.get("LLM_BASE_URL") or _DEFAULT_BASE_URLS.get(LLM_PROVIDER)
if not LLM_BASE_URL:
    raise ValueError(f"Unknown LLM_PROVIDER {LLM_PROVIDER!r}; set LLM_BASE_URL or use groq|ollama")
LLM_MODEL = os.environ.get("LLM_MODEL") or _DEFAULT_MODELS.get(LLM_PROVIDER, "")
LLM_TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "120"))

# Qwen 3 "thinking" mode adds latency and <think> blocks; disable it by default.
_DISABLE_THINKING = os.environ.get("LLM_DISABLE_THINKING", "1") != "0"

# Extra kwargs passed to every chat completion call.
LLM_EXTRA_KWARGS: dict = {}
# Reasoning tokens count against max_tokens: with thinking on, short JSON replies
# come back empty (finish_reason=length). Groq (Qwen), OpenCode Go and Ollama accept "none".
if _DISABLE_THINKING and (
    (LLM_PROVIDER in ("groq", "ollama") and "qwen" in LLM_MODEL.lower()) or LLM_PROVIDER == "opencode-go"
):
    LLM_EXTRA_KWARGS["reasoning_effort"] = "none"

# Older Ollama builds ignore reasoning_effort, so Qwen 3 also gets /no_think in the prompt
# (current builds ignore that suffix and need reasoning_effort; verified on Ollama 0.30.7).
_NO_THINK_SUFFIX = (
    "\n/no_think"
    if _DISABLE_THINKING and LLM_PROVIDER == "ollama" and "qwen3" in LLM_MODEL.lower()
    else ""
)

_client: Any = None


def get_client() -> OpenAI:
    global _client
    if _client is None:
        key = os.environ.get("LLM_API_KEY")
        key_vars = _KEY_ENV_VARS.get(LLM_PROVIDER, ())
        for var in key_vars:
            key = key or os.environ.get(var)
        if not key and key_vars:
            raise RuntimeError(f"No API key: set LLM_API_KEY or {' / '.join(key_vars)}")
        _client = OpenAI(
            api_key=key or "ollama",
            base_url=LLM_BASE_URL,
            timeout=LLM_TIMEOUT,
            max_retries=3,  # SDK retries 429 / 5xx with backoff
            default_headers={"User-Agent": _USER_AGENT},
        )
    return _client


def set_client(client: Any) -> None:
    """Inject a client (tests, eval script). Pass None to fall back to the real one."""
    global _client
    _client = client


# ── Output cleaning ──────────────────────────────────────────────────────────

class LLMOutputError(RuntimeError):
    """The model never produced output that passed validation."""


def clean_response(text: str) -> str:
    """Strip <think> blocks and markdown fences that models add despite instructions."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"^.*?</think>", "", text, flags=re.DOTALL)  # unopened/truncated think block
    text = re.sub(r"^```[a-zA-Z]*\n?", "", text.strip())
    text = re.sub(r"\n?```$", "", text.strip())
    return text.strip()


def extract_json(text: str) -> Any:
    """Parse JSON from a model reply, tolerating chatter before or after it."""
    text = clean_response(text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        raise ValueError("reply contains no JSON")
    start = min(starts)
    end = text.rfind("}" if text[start] == "{" else "]")
    if end <= start:
        raise ValueError("reply contains no complete JSON value")
    return json.loads(text[start:end + 1])


# ── Call log (C1 / C2 KPIs) ──────────────────────────────────────────────────

@dataclass
class CallRecord:
    tag: str              # which caller, e.g. "interpreter", "curator", "verbalised_sampling"
    model: str
    ok: bool              # produced valid output eventually
    first_try_ok: bool    # valid on the first attempt (C1)
    attempts: int
    latency_s: float      # wall time across all attempts (C2)
    error: str | None = None


CALL_LOG: list[CallRecord] = []


def reset_call_log() -> None:
    CALL_LOG.clear()


# ── Main entry point ─────────────────────────────────────────────────────────

def chat_json(
    system: str,
    user: str,
    *,
    validate: Callable[[Any], T],
    tag: str,
    temperature: float = 0.2,
    max_tokens: int = 800,
    retries: int = 1,
    json_mode: bool = False,
    model: str | None = None,
) -> T:
    """
    Call the LLM and return validate(parsed_json).

    `validate` receives the parsed JSON and must return the typed result or raise
    (ValueError, pydantic.ValidationError, KeyError, ...). On a parse or validation
    failure the model is shown its reply plus the error and asked again, up to
    `retries` extra times. Transport/API errors are not retried here (the SDK
    already retries 429/5xx) and propagate unchanged.

    json_mode=True requests response_format=json_object: the reply must then be
    a JSON *object*, not a bare array.
    """
    model = model or LLM_MODEL
    messages: list[dict] = [
        {"role": "system", "content": system},
        {"role": "user", "content": user + _NO_THINK_SUFFIX},
    ]
    extra = dict(LLM_EXTRA_KWARGS)
    if LLM_PROVIDER == "opencode-go":
        # OpenCode asks for a stable session id per conversation (one chat_json call + its retries).
        extra["extra_headers"] = {"x-opencode-session": f"std-{uuid.uuid4().hex}"}
    if json_mode:
        extra["response_format"] = {"type": "json_object"}

    start = time.perf_counter()
    last_err: Exception | None = None

    def record(ok: bool, first_try_ok: bool, attempts: int, error: str | None = None) -> None:
        CALL_LOG.append(CallRecord(
            tag=tag, model=model, ok=ok, first_try_ok=first_try_ok, attempts=attempts,
            latency_s=round(time.perf_counter() - start, 3), error=error,
        ))

    for attempt in range(retries + 1):
        try:
            response = get_client().chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                **extra,
            )
        except Exception as exc:
            record(False, False, attempt + 1, f"api: {exc}")
            raise
        raw = response.choices[0].message.content or ""
        logger.debug("%s raw response (attempt %d): %s", tag, attempt + 1, raw[:500])
        try:
            result = validate(extract_json(raw))
        except Exception as exc:
            last_err = exc
            msg = str(exc)[:500]
            logger.warning("%s: invalid output on attempt %d: %s", tag, attempt + 1, msg)
            messages = messages + [
                {"role": "assistant", "content": raw},
                {"role": "user", "content": f"Your reply was invalid: {msg}\nReply again with ONLY the corrected JSON."},
            ]
            continue
        record(True, attempt == 0, attempt + 1)
        return result

    record(False, False, retries + 1, str(last_err)[:500])
    raise LLMOutputError(f"{tag}: no valid output after {retries + 1} attempts: {last_err}") from last_err
