"""Tests for divergence.llm_call.call_text (all fake-client, no network, no real keys)."""
from __future__ import annotations

import inspect
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from divergence import llm_call
from divergence.llm_call import LLMError, PROVIDERS, TEXT_PROVIDERS, call_text


def _make_response(
    content: str | None = "ANSWER: ok",
    finish_reason: str = "stop",
    model: str = "gpt-oss-120b-v1",
    prompt_tokens: int = 120,
    completion_tokens: int = 45,
    reasoning_tokens: int | None = 15,
    system_fingerprint: str | None = "fp_123",
    reasoning_content: str | None = "step by step",
):
    details = (
        SimpleNamespace(reasoning_tokens=reasoning_tokens)
        if reasoning_tokens is not None
        else None
    )
    usage = SimpleNamespace(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        completion_tokens_details=details,
    )
    message = SimpleNamespace(content=content, reasoning_content=reasoning_content)
    choice = SimpleNamespace(message=message, finish_reason=finish_reason)
    return SimpleNamespace(
        choices=[choice],
        model=model,
        usage=usage,
        system_fingerprint=system_fingerprint,
    )


class FakeClient:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class FakeStatusError(Exception):
    def __init__(self, message: str, status_code: int | None = None, code: str | None = None, body=None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.body = body


class APIConnectionError(Exception):
    pass


class APITimeoutError(APIConnectionError):
    pass


def _clear_divergence_env(monkeypatch):
    for name in (
        "DIVERGENCE_TEMPERATURE",
        "DIVERGENCE_SEED",
        "DIVERGENCE_DEV",
        "DIVERGENCE_PROVIDER",
        "DIVERGENCE_REPLAY",
    ):
        monkeypatch.delenv(name, raising=False)


def test_providers_and_call_json_unchanged():
    assert set(PROVIDERS) == {"featherless", "anthropic"}
    assert "azure" not in PROVIDERS
    assert TEXT_PROVIDERS == {
        "azure": {
            "key_env": "DIVERGENCE_AZURE_KEY",
            "endpoint_env": "DIVERGENCE_AZURE_ENDPOINT",
        }
    }
    sig = inspect.signature(llm_call.call_json)
    assert list(sig.parameters) == [
        "system",
        "user_content",
        "model_key",
        "max_tokens",
        "node_name",
        "cache_key_system",
        "cache_key_content",
    ]


def test_exact_kwargs_and_result_fields_and_saved_messages(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    messages = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]
    fake = FakeClient([_make_response()])
    waits: list[float] = []

    res = call_text(
        messages,
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=8192,
        reasoning_effort="medium",
        cache_dir=tmp_path / "cache",
        client=fake,
        sleep=waits.append,
    )

    assert len(fake.calls) == 1
    assert set(fake.calls[0]) == {
        "model",
        "messages",
        "max_completion_tokens",
        "reasoning_effort",
    }
    assert fake.calls[0] == {
        "model": "gpt-oss-120b",
        "messages": messages,
        "max_completion_tokens": 8192,
        "reasoning_effort": "medium",
    }
    assert waits == []
    expected_keys = {
        "text",
        "finish_reason",
        "model_requested",
        "model_returned",
        "reasoning_effort",
        "max_tokens",
        "in_tokens",
        "out_tokens",
        "reasoning_tokens",
        "system_fingerprint",
        "called_at",
        "elapsed_s",
        "attempts",
        "reasoning_text",
        "cached",
    }
    assert set(res) == expected_keys
    assert res["text"] == "ANSWER: ok"
    assert res["finish_reason"] == "stop"
    assert res["model_requested"] == "gpt-oss-120b"
    assert res["model_returned"] == "gpt-oss-120b-v1"
    assert res["in_tokens"] == 120
    assert res["out_tokens"] == 45
    assert res["reasoning_tokens"] == 15
    assert res["system_fingerprint"] == "fp_123"
    assert res["reasoning_text"] == "step by step"
    assert res["attempts"] == 1
    assert res["cached"] is False
    assert res["called_at"].endswith("+00:00")

    files = list((tmp_path / "cache").glob("*.json"))
    assert len(files) == 1
    saved = json.loads(files[0].read_text(encoding="utf-8"))
    assert saved["messages"] == messages
    assert saved["text"] == "ANSWER: ok"


def test_cache_hit_and_two_cache_dirs(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    messages = [{"role": "user", "content": "lantern"}]
    fake = FakeClient([_make_response(content="first"), _make_response(content="second")])

    r1 = call_text(
        messages,
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c1",
        client=fake,
    )
    r2 = call_text(
        messages,
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c1",
        client=fake,
    )
    r3 = call_text(
        messages,
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c2",
        client=fake,
    )

    assert len(fake.calls) == 2
    assert r1["cached"] is False and r1["text"] == "first"
    assert r2["cached"] is True and r2["text"] == "first"
    assert r3["cached"] is False and r3["text"] == "second"


def test_none_content_and_missing_reasoning_fields(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    fake = FakeClient([
        _make_response(content=None, reasoning_tokens=None, reasoning_content=None),
    ])
    res = call_text(
        [{"role": "user", "content": "q"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c",
        client=fake,
    )
    assert res["text"] == ""
    assert res["reasoning_tokens"] is None
    assert res["reasoning_text"] is None


@pytest.mark.parametrize(
    "env_name, env_val",
    [
        ("DIVERGENCE_TEMPERATURE", "0.5"),
        ("DIVERGENCE_SEED", "42"),
        ("DIVERGENCE_DEV", "1"),
        ("DIVERGENCE_PROVIDER", "featherless"),
    ],
)
def test_forbidden_env_vars_stop_before_call(tmp_path, monkeypatch, env_name, env_val):
    _clear_divergence_env(monkeypatch)
    monkeypatch.setenv(env_name, env_val)
    fake = FakeClient([_make_response()])
    with pytest.raises(LLMError, match=env_name):
        call_text(
            [{"role": "user", "content": "q"}],
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=tmp_path / "c",
            client=fake,
        )
    assert fake.calls == []


@pytest.mark.parametrize(
    "subpath",
    [
        "replay_cache",
        "replay_cache/sub",
        "runs",
        "runs/sub",
        "corpus",
        "corpus/sub",
    ],
)
def test_frozen_cache_dirs_refused(monkeypatch, subpath):
    _clear_divergence_env(monkeypatch)
    pkg_dir = Path(llm_call.__file__).resolve().parent
    fake = FakeClient([_make_response()])
    with pytest.raises(LLMError, match="frozen"):
        call_text(
            [{"role": "user", "content": "q"}],
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=pkg_dir / subpath,
            client=fake,
        )
    assert fake.calls == []


def test_damaged_cache_file_raises_not_miss(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    messages = [{"role": "user", "content": "q"}]
    key = llm_call._text_cache_key("azure", "gpt-oss-120b", messages, 100, "medium")
    (cache_dir / f"{key}.json").write_text("{broken", encoding="utf-8")

    fake = FakeClient([_make_response()])
    with pytest.raises(LLMError, match="Damaged cache"):
        call_text(
            messages,
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=cache_dir,
            client=fake,
        )
    assert fake.calls == []

    # Valid JSON missing required fields also errors.
    (cache_dir / f"{key}.json").write_text(json.dumps({"text": "x"}), encoding="utf-8")
    with pytest.raises(LLMError, match="Damaged cache"):
        call_text(
            messages,
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=cache_dir,
            client=fake,
        )
    assert fake.calls == []


def test_replay_mode_hit_and_miss(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    messages = [{"role": "user", "content": "q"}]
    cache_dir = tmp_path / "cache"
    fake = FakeClient([_make_response(content="saved")])
    call_text(
        messages,
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=cache_dir,
        client=fake,
    )
    monkeypatch.setenv("DIVERGENCE_REPLAY", "1")
    hit = call_text(
        messages,
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=cache_dir,
        client=None,
    )
    assert hit["cached"] is True and hit["text"] == "saved"

    with pytest.raises(LLMError, match="DIVERGENCE_REPLAY=1"):
        call_text(
            [{"role": "user", "content": "other"}],
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=cache_dir,
            client=None,
        )


def test_content_filter_400_is_normal_cached_result(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    err = FakeStatusError("filtered", status_code=400, code="content_filter")
    fake = FakeClient([err])
    waits: list[float] = []
    res = call_text(
        [{"role": "user", "content": "q"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c",
        client=fake,
        sleep=waits.append,
    )
    assert waits == []
    assert res["text"] == ""
    assert res["finish_reason"] == "content_filter"
    assert res["in_tokens"] == 0
    assert res["out_tokens"] == 0
    assert res["reasoning_tokens"] is None
    assert res["reasoning_text"] is None
    assert res["attempts"] == 1
    assert res["cached"] is False

    # Cached on second call.
    res2 = call_text(
        [{"role": "user", "content": "q"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c",
        client=fake,
        sleep=waits.append,
    )
    assert len(fake.calls) == 1
    assert res2["cached"] is True and res2["finish_reason"] == "content_filter"


def test_content_filter_body_shape(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    err = FakeStatusError("filtered", status_code=400, body={"error": {"code": "content_filter"}})
    fake = FakeClient([err])
    res = call_text(
        [{"role": "user", "content": "q"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c",
        client=fake,
    )
    assert res["finish_reason"] == "content_filter" and res["text"] == ""


def test_retry_waits_and_fifth_failure_redacts_key(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    fake_secret = "invented-unit-test-secret-xyz"
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", fake_secret)

    # 4 failures then success.
    outcomes = [
        FakeStatusError("rate", status_code=429),
        FakeStatusError("badgw", status_code=502),
        APIConnectionError("conn dropped"),
        APITimeoutError("timed out"),
        _make_response(content="ok after retries"),
    ]
    fake = FakeClient(outcomes)
    waits: list[float] = []
    res = call_text(
        [{"role": "user", "content": "q1"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c1",
        client=fake,
        sleep=waits.append,
    )
    assert waits == [5, 10, 20, 40]
    assert res["attempts"] == 5
    assert res["text"] == "ok after retries"

    # 5 failures -> LLMError with provider, model, status, redacted message.
    outcomes_fail = [
        FakeStatusError(f"boom {fake_secret}", status_code=503)
        for _ in range(5)
    ]
    fake_fail = FakeClient(outcomes_fail)
    waits_fail: list[float] = []
    with pytest.raises(LLMError) as exc_info:
        call_text(
            [{"role": "user", "content": "q2"}],
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=tmp_path / "c2",
            client=fake_fail,
            sleep=waits_fail.append,
        )
    assert waits_fail == [5, 10, 20, 40]
    msg = str(exc_info.value)
    assert "azure" in msg
    assert "gpt-oss-120b" in msg
    assert "503" in msg
    assert fake_secret not in msg
    assert "***" in msg


def test_non_retryable_errors_stop_immediately_and_redact(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    fake_secret = "invented-unit-test-secret-401"
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", fake_secret)

    for err in (
        FakeStatusError(f"bad auth {fake_secret}", status_code=401),
        FakeStatusError("forbidden", status_code=403),
        FakeStatusError("bad req", status_code=400, code="invalid_request"),
        ValueError("local bug"),
    ):
        fake = FakeClient([err])
        waits: list[float] = []
        with pytest.raises(LLMError) as exc_info:
            call_text(
                [{"role": "user", "content": "q"}],
                provider="azure",
                model="gpt-oss-120b",
                max_tokens=100,
                reasoning_effort="medium",
                cache_dir=tmp_path / "c",
                client=fake,
                sleep=waits.append,
            )
        assert len(fake.calls) == 1
        assert waits == []
        assert fake_secret not in str(exc_info.value)


@pytest.mark.parametrize(
    "bad_endpoint",
    [
        "",
        "http://demo.openai.azure.com",
        "https://demo.evil.com",
        "https://evil.com/.openai.azure.com",
        "https://demo.openai.azure.com.evil.com",
        "https://.openai.azure.com",
        "https://demo.openai.azure.com/extra",
        "https://demo.openai.azure.com?foo=bar",
        "https://user:pass@demo.openai.azure.com",
    ],
)
def test_azure_endpoint_validation_rejects_bad_urls(tmp_path, monkeypatch, bad_endpoint):
    _clear_divergence_env(monkeypatch)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-placeholder")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", bad_endpoint)
    with pytest.raises(LLMError, match="DIVERGENCE_AZURE_ENDPOINT"):
        call_text(
            [{"role": "user", "content": "q"}],
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=tmp_path / "c",
            client=None,
        )


@pytest.mark.parametrize(
    "good_endpoint, expected_base",
    [
        ("https://demo.openai.azure.com", "https://demo.openai.azure.com/openai/v1/"),
        ("https://demo.services.ai.azure.com/", "https://demo.services.ai.azure.com/openai/v1/"),
    ],
)
def test_real_client_created_lazily_with_expected_settings(
    tmp_path, monkeypatch, good_endpoint, expected_base
):
    _clear_divergence_env(monkeypatch)
    fake_secret = "invented-placeholder"
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", fake_secret)
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", good_endpoint)

    created: list[dict] = []
    fake_client = FakeClient([_make_response(content="via fake openai")])

    class FakeOpenAI:
        def __init__(self, **kwargs):
            created.append(kwargs)
            self.chat = fake_client.chat

    fake_openai_mod = types.SimpleNamespace(OpenAI=FakeOpenAI)
    monkeypatch.setitem(sys.modules, "openai", fake_openai_mod)

    res = call_text(
        [{"role": "user", "content": "q"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c",
        client=None,
    )
    assert res["text"] == "via fake openai"
    assert created == [
        {
            "api_key": fake_secret,
            "base_url": expected_base,
            "max_retries": 0,
            "timeout": 300,
        }
    ]


def test_old_azure_env_names_are_ignored(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    monkeypatch.delenv("DIVERGENCE_AZURE_KEY", raising=False)
    monkeypatch.delenv("DIVERGENCE_AZURE_ENDPOINT", raising=False)
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "invented-old-key")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://old.openai.azure.com")

    with pytest.raises(LLMError, match="DIVERGENCE_AZURE_KEY"):
        call_text(
            [{"role": "user", "content": "q"}],
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=tmp_path / "c1",
            client=None,
        )

    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-new-key")
    with pytest.raises(LLMError, match="DIVERGENCE_AZURE_ENDPOINT"):
        call_text(
            [{"role": "user", "content": "q"}],
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=tmp_path / "c2",
            client=None,
        )


def test_cache_key_includes_reasoning_effort_and_max_tokens(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    messages = [{"role": "user", "content": "lantern"}]
    cache_dir = tmp_path / "cache"
    fake = FakeClient([
        _make_response(content="r_med_100"),
        _make_response(content="r_high_100"),
        _make_response(content="r_med_200"),
    ])

    r1 = call_text(
        messages,
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=cache_dir,
        client=fake,
    )
    r2 = call_text(
        messages,
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="high",
        cache_dir=cache_dir,
        client=fake,
    )
    r3 = call_text(
        messages,
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=200,
        reasoning_effort="medium",
        cache_dir=cache_dir,
        client=fake,
    )

    assert len(fake.calls) == 3
    assert r1["cached"] is False and r1["text"] == "r_med_100"
    assert r2["cached"] is False and r2["text"] == "r_high_100"
    assert r3["cached"] is False and r3["text"] == "r_med_200"

    k1 = llm_call._text_cache_key("azure", "gpt-oss-120b", messages, 100, "medium")
    k2 = llm_call._text_cache_key("azure", "gpt-oss-120b", messages, 100, "high")
    k3 = llm_call._text_cache_key("azure", "gpt-oss-120b", messages, 200, "medium")
    assert len({k1, k2, k3}) == 3
