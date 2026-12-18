"""
Rate-limit patience for long simulation runs, without touching the app.

Wraps the app's OpenAI-compatible client (llm_client.get_client()) and installs it
with llm_client.set_client(). On a 429 it waits the time the provider asks for
("Please try again in 17.0s") and tries again, so one rate-limited call does not
throw away the other runs of a repeated-sampling deck. The prompts, parameters
and replies are untouched.
"""
import re
import threading
import time

_WAIT = re.compile(r"try again in ([0-9.]+)\s*(ms|s|m)", re.I)


def _wait_seconds(exc: Exception, attempt: int) -> float:
    m = _WAIT.search(str(exc))
    if m:
        value, unit = float(m.group(1)), m.group(2).lower()
        return value / 1000 if unit == "ms" else value * 60 if unit == "m" else value
    return min(60.0, 5.0 * 2 ** attempt)


class DailyLimitReached(RuntimeError):
    """The provider's tokens- or requests-per-day quota is used up: waiting minutes per call is pointless."""


class _Completions:
    def __init__(self, inner, max_wait_tries: int, lock: threading.Lock):
        self._inner, self._tries, self._lock = inner, max_wait_tries, lock
        self.waited_s = 0.0

    def create(self, **kwargs):
        for attempt in range(self._tries):
            try:
                return self._inner.create(**kwargs)
            except Exception as exc:  # noqa: BLE001
                is_rate = getattr(exc, "status_code", None) == 429 or "rate limit" in str(exc).lower()
                if not is_rate or attempt == self._tries - 1:
                    raise
                if "(TPD)" in str(exc) or "(RPD)" in str(exc):
                    raise DailyLimitReached(str(exc)[:300]) from exc
                wait = _wait_seconds(exc, attempt) + 1.0
                reason = re.search(r"on ([a-z ]+\([A-Z]+\)): Limit (\d+), Used (\d+)", str(exc))
                print(f"  [429] {reason.group(1) + ' limit ' + reason.group(2) + ', used ' + reason.group(3) if reason else str(exc)[:160]}"
                      f"; waiting {wait:.0f}s", flush=True)
                with self._lock:
                    self.waited_s += wait
                time.sleep(wait)
        raise RuntimeError("unreachable")


class _Chat:
    def __init__(self, completions):
        self.completions = completions


class PatientClient:
    """Duck-types the parts of openai.OpenAI that llm_client uses (client.chat.completions.create)."""

    def __init__(self, inner, max_wait_tries: int = 12):
        self._inner = inner
        self.chat = _Chat(_Completions(inner.chat.completions, max_wait_tries, threading.Lock()))

    @property
    def waited_s(self) -> float:
        return self.chat.completions.waited_s

    def __getattr__(self, name):
        return getattr(self._inner, name)


def install() -> PatientClient:
    from app.services import llm_client
    client = PatientClient(llm_client.get_client())
    llm_client.set_client(client)
    return client
