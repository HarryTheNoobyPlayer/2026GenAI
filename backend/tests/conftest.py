"""
Shared test fixtures. No network or API key needed: `fake_llm` swaps the
OpenAI client for a scripted stand-in.

Usage:
    def test_x(fake_llm, profile, pool):
        fake = fake_llm(lambda req: '["p001", "p002"]')
        ...
        assert len(fake.calls) == 1

`req` is the kwargs dict passed to chat.completions.create (model, messages,
temperature, max_tokens, ...). Return the reply text as a string.
"""
from types import SimpleNamespace

import dotenv
import pytest

# Tests must not read the real root .env: app.main and eval.run_eval call load_dotenv()
# on import, which would leak API keys and study settings (e.g. REPEATED_SAMPLING_RUNS)
# into os.environ mid-session. Replace it before any test module imports them.
dotenv.load_dotenv = lambda *args, **kwargs: False

from app.models.schemas import TripProfile
from app.services import llm_client
from app.services.data.mock_pool import MOCK_POOL


class FakeLLM:
    def __init__(self, responder):
        self.responder = responder
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        content = self.responder(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


@pytest.fixture
def fake_llm():
    llm_client.reset_call_log()

    def install(responder) -> FakeLLM:
        fake = FakeLLM(responder)
        llm_client.set_client(fake)
        return fake

    yield install
    llm_client.set_client(None)
    llm_client.reset_call_log()


@pytest.fixture
def profile() -> TripProfile:
    return TripProfile(destination="Amsterdam", dates="3 days", companion_type="couple")


@pytest.fixture
def pool() -> list[dict]:
    """The 15 hardcoded Amsterdam places (fresh copies)."""
    return [dict(p) for p in MOCK_POOL]


@pytest.fixture(autouse=True)
def no_activity_type_lookup(monkeypatch):
    """The pool filter's LLM lookup of place types answers None (words only) unless a test installs its own."""
    from app.services.data import activity_types
    monkeypatch.setattr(activity_types, "types_for_activity", lambda activity: None)
