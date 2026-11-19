"""
Shared Groq client and response-cleaning utilities.

To swap to Ollama later:
  - Replace `_make_client()` to return an ollama-compatible client
  - Or set GROQ_API_KEY to point at a local Ollama OpenAI-compat endpoint
"""
import os
import re
import logging
from groq import Groq

logger = logging.getLogger(__name__)

_client: Groq | None = None


def get_client() -> Groq:
    global _client
    if _client is None:
        _client = Groq(api_key=os.environ["GROQ_API_KEY"])
    return _client


# Default model — change LLM_MODEL in .env to switch everywhere
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen/qwen3.8-27b")

# Extra kwargs passed to every chat completion call.
# reasoning_effort: "none" disables Qwen's <think> mode so it replies immediately.
LLM_EXTRA_KWARGS: dict = {}
if "qwen" in LLM_MODEL:
    LLM_EXTRA_KWARGS["reasoning_effort"] = "none"


def clean_response(text: str) -> str:
    """Strip <think> blocks and markdown fences that models add despite instructions."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"^```[a-zA-Z]*\n?", "", text.strip())
    text = re.sub(r"\n?```$", "", text.strip())
    return text.strip()
