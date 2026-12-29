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
    content_filter_results=None,
    include_cfr: bool = True,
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
    choice_kwargs = {"message": message, "finish_reason": finish_reason}
    if include_cfr:
        choice_kwargs["content_filter_results"] = content_filter_results
    choice = SimpleNamespace(**choice_kwargs)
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
        "block_label",
        "flagged",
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
    assert res["block_label"] is None
    assert res["flagged"] == []
    assert res["called_at"].endswith("+00:00")

    files = list((tmp_path / "cache").glob("*.json"))
    assert len(files) == 1
    saved = json.loads(files[0].read_text(encoding="utf-8"))
    assert saved["messages"] == messages
    assert saved["text"] == "ANSWER: ok"
    assert saved["block_label"] is None
    assert saved["flagged"] == []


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
    assert res["block_label"] == "unknown"
    assert res["flagged"] == []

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
    assert res2["block_label"] == "unknown" and res2["flagged"] == []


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


# ---------------------------------------------------------------- C3 blocked replies

def _sample_blocked_400_body(content: str = "") -> dict:
    return {
        "id": "chatcmpl-invented-1",
        "model": "gpt-oss-120b",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "content_filter",
                "content_filter_results": {
                    "error": {
                        "code": "content_filter",
                        "message": "Response content blocked by label 'IPNLCitations'.",
                    }
                },
            }
        ],
        "usage": {"prompt_tokens": 5750, "completion_tokens": 623, "total_tokens": 6373},
        "created": 1,
        "object": "chat.completion",
        "prompt_filter_results": None,
    }


def test_blocked_400_choices_shape_label_tokens_and_cache(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    body = _sample_blocked_400_body(content="")
    err = FakeStatusError("Error code: 400", status_code=400, code=None, body=body)
    fake = FakeClient([err])
    waits: list[float] = []
    cache_dir = tmp_path / "c"

    res = call_text(
        [{"role": "user", "content": "invented query"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=8192,
        reasoning_effort="medium",
        cache_dir=cache_dir,
        client=fake,
        sleep=waits.append,
    )
    assert waits == []
    assert len(fake.calls) == 1
    assert res["text"] == ""
    assert res["finish_reason"] == "content_filter"
    assert res["block_label"] == "IPNLCitations"
    assert res["flagged"] == []
    assert res["in_tokens"] == 5750
    assert res["out_tokens"] == 623
    assert res["model_returned"] == "gpt-oss-120b"
    assert res["attempts"] == 1
    assert res["cached"] is False

    cached_files = list(cache_dir.glob("*.json"))
    assert len(cached_files) == 1
    saved = json.loads(cached_files[0].read_text(encoding="utf-8"))
    assert saved["block_label"] == "IPNLCitations"
    assert saved["flagged"] == []
    assert saved["in_tokens"] == 5750
    assert saved["out_tokens"] == 623

    res2 = call_text(
        [{"role": "user", "content": "invented query"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=8192,
        reasoning_effort="medium",
        cache_dir=cache_dir,
        client=fake,
        sleep=waits.append,
    )
    assert len(fake.calls) == 1
    assert res2["cached"] is True
    assert res2["block_label"] == "IPNLCitations"
    assert res2["flagged"] == []


def test_blocked_400_choices_drops_partial_content(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    partial = "invented-partial-400-marker"
    body = _sample_blocked_400_body(content=partial)
    err = FakeStatusError("Error code: 400", status_code=400, code=None, body=body)
    fake = FakeClient([err])
    cache_dir = tmp_path / "c"

    res = call_text(
        [{"role": "user", "content": "invented query"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=8192,
        reasoning_effort="medium",
        cache_dir=cache_dir,
        client=fake,
    )
    assert res["text"] == ""
    assert res["finish_reason"] == "content_filter"
    assert res["block_label"] == "IPNLCitations"
    assert partial not in json.dumps(res)
    saved_raw = next(cache_dir.glob("*.json")).read_text(encoding="utf-8")
    assert partial not in saved_raw


def test_blocked_prompt_innererror_categories_both_shapes(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    body_nested = {
        "error": {
            "code": "content_filter",
            "message": "Prompt blocked by policy.",
            "innererror": {
                "content_filter_result": {
                    "violence": {"filtered": True, "severity": "high"},
                    "hate": {"filtered": False, "detected": True},
                    "self_harm": {"filtered": True, "severity": "medium"},
                }
            },
        }
    }
    err1 = FakeStatusError("blocked", status_code=400, body=body_nested)
    r1 = call_text(
        [{"role": "user", "content": "q1"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c1",
        client=FakeClient([err1]),
    )
    assert r1["text"] == ""
    assert r1["finish_reason"] == "content_filter"
    assert r1["block_label"] == "self_harm,violence"
    assert r1["flagged"] == []
    assert r1["in_tokens"] == 0
    assert r1["out_tokens"] == 0
    assert r1["model_returned"] is None

    body_direct = {
        "code": "content_filter",
        "innererror": {
            "content_filter_result": {
                "jailbreak": {"filtered": True, "detected": True},
                "hate": {"filtered": False, "detected": True},
            }
        },
    }
    err2 = FakeStatusError("blocked", status_code=400, body=body_direct)
    r2 = call_text(
        [{"role": "user", "content": "q2"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c2",
        client=FakeClient([err2]),
    )
    assert r2["block_label"] == "jailbreak"
    assert r2["flagged"] == []


def test_status_200_blocked_reply_is_blanked_and_labelled(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    partial = "invented-partial-200-marker"
    cfr = {
        "error": {
            "code": "content_filter",
            "message": "Blocked by label 'CustomTag-2'.",
        },
        "hate": {"filtered": True, "detected": True},
    }
    fake = FakeClient([
        _make_response(content=partial, finish_reason="content_filter", content_filter_results=cfr),
    ])
    cache_dir = tmp_path / "c"
    res = call_text(
        [{"role": "user", "content": "q"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=cache_dir,
        client=fake,
    )
    assert res["text"] == ""
    assert res["finish_reason"] == "content_filter"
    assert res["block_label"] == "CustomTag-2"
    assert res["flagged"] == []
    assert partial not in json.dumps(res)
    saved_raw = next(cache_dir.glob("*.json")).read_text(encoding="utf-8")
    assert partial not in saved_raw

    # Label longer than 60 characters falls back to filtered category.
    long_label = "A" * 61
    cfr_long = {
        "error": {"code": "content_filter", "message": f"Blocked by label '{long_label}'."},
        "sexual": {"filtered": True, "detected": True},
    }
    res_long = call_text(
        [{"role": "user", "content": "q_long"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c_long",
        client=FakeClient([
            _make_response(content="partial", finish_reason="content_filter", content_filter_results=cfr_long),
        ]),
    )
    assert res_long["text"] == ""
    assert res_long["block_label"] == "sexual"


def test_status_200_stop_flagged_filtering_and_empty_shapes(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    cfr = {
        "violence": {"filtered": False, "detected": True},
        "hate": {"filtered": False, "detected": True},
        "self_harm": {"filtered": True, "detected": True},
        "sexual": {"filtered": False, "detected": False},
        "error": {"code": "info", "message": "ok"},
    }
    r1 = call_text(
        [{"role": "user", "content": "q1"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=100,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c1",
        client=FakeClient([_make_response(content="normal text", content_filter_results=cfr)]),
    )
    assert r1["text"] == "normal text"
    assert r1["block_label"] is None
    assert r1["flagged"] == ["hate", "violence"]

    # None, error-only, and missing attribute -> flagged == [].
    for idx, resp in enumerate((
        _make_response(content="ok", content_filter_results=None),
        _make_response(content="ok", content_filter_results={"error": {"code": "x", "message": "y"}}),
        _make_response(content="ok", include_cfr=False),
    )):
        r = call_text(
            [{"role": "user", "content": f"q_empty_{idx}"}],
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=tmp_path / f"ce_{idx}",
            client=FakeClient([resp]),
        )
        assert r["block_label"] is None
        assert r["flagged"] == []


def test_400_choices_non_filter_raises_without_body_text(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    marker = "invented-body-marker-do-not-leak"
    fake_secret = "invented-unit-test-secret-choices"
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", fake_secret)
    body = {
        "id": "chatcmpl-invented-2",
        "model": "gpt-oss-120b",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": f"{marker} {fake_secret}"},
                "finish_reason": "stop",
            }
        ],
    }
    err = FakeStatusError(f"Error code: 400 - {body}", status_code=400, code=None, body=body)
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
    msg = str(exc_info.value)
    assert "azure" in msg
    assert "gpt-oss-120b" in msg
    assert "400" in msg
    assert "stop" in msg
    assert marker not in msg
    assert fake_secret not in msg

    # If the secret itself appeared in finish_reason, it is still replaced with ***.
    body_secret_fr = {
        "choices": [{"index": 0, "message": {"content": marker}, "finish_reason": fake_secret}],
    }
    err2 = FakeStatusError("err", status_code=400, code=None, body=body_secret_fr)
    with pytest.raises(LLMError) as exc_info2:
        call_text(
            [{"role": "user", "content": "q2"}],
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=tmp_path / "c2",
            client=FakeClient([err2]),
        )
    msg2 = str(exc_info2.value)
    assert marker not in msg2
    assert fake_secret not in msg2
    assert "***" in msg2


def test_real_openai_sdk_blocked_error_and_extra_cfr(tmp_path, monkeypatch):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    from openai.types.chat import ChatCompletion

    _clear_divergence_env(monkeypatch)
    body = _sample_blocked_400_body(content="invented-sdk-partial-marker")
    real_client = openai.OpenAI(
        api_key="invented-placeholder",
        base_url="https://demo.openai.azure.com/openai/v1/",
        max_retries=0,
    )
    req = httpx.Request("POST", "https://demo.openai.azure.com/openai/v1/chat/completions")
    resp = httpx.Response(400, json=body, request=req)
    sdk_err = real_client._make_status_error_from_response(resp)
    assert isinstance(sdk_err, openai.BadRequestError)
    assert sdk_err.code is None

    r_blocked = call_text(
        [{"role": "user", "content": "q_blocked"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=8192,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c_blocked",
        client=FakeClient([sdk_err]),
    )
    assert r_blocked["text"] == ""
    assert r_blocked["finish_reason"] == "content_filter"
    assert r_blocked["block_label"] == "IPNLCitations"
    assert r_blocked["flagged"] == []
    assert r_blocked["in_tokens"] == 5750
    assert r_blocked["out_tokens"] == 623
    assert r_blocked["model_returned"] == "gpt-oss-120b"
    assert "invented-sdk-partial-marker" not in json.dumps(r_blocked)

    completion = ChatCompletion.model_validate({
        "id": "chatcmpl-invented-3",
        "model": "gpt-oss-120b",
        "created": 1,
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "invented reply"},
                "finish_reason": "stop",
                "content_filter_results": {
                    "violence": {"filtered": False, "detected": True},
                    "hate": {"filtered": False, "detected": True},
                    "self_harm": {"filtered": True, "detected": True},
                },
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    })
    r_ok = call_text(
        [{"role": "user", "content": "q_ok"}],
        provider="azure",
        model="gpt-oss-120b",
        max_tokens=8192,
        reasoning_effort="medium",
        cache_dir=tmp_path / "c_ok",
        client=FakeClient([completion]),
    )
    assert r_ok["text"] == "invented reply"
    assert r_ok["block_label"] is None
    assert r_ok["flagged"] == ["hate", "violence"]


def test_content_filter_403_raises_llm_error_and_does_not_cache(tmp_path, monkeypatch):
    _clear_divergence_env(monkeypatch)
    cache_dir = tmp_path / "cache"
    err = FakeStatusError("filtered", status_code=403, code="content_filter")
    fake = FakeClient([err])
    with pytest.raises(LLMError):
        call_text(
            [{"role": "user", "content": "invented query"}],
            provider="azure",
            model="gpt-oss-120b",
            max_tokens=100,
            reasoning_effort="medium",
            cache_dir=cache_dir,
            client=fake,
        )
    assert len(fake.calls) == 1
    assert list(cache_dir.glob("*.json")) == []
