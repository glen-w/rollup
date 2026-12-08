"""Offline unit tests for provider option normalisation and validation."""

from __future__ import annotations

import pytest

from rollup.provider_options import (
    ProviderOptionsError,
    cache_options_json,
    canonicalize_api_base,
    normalize_litellm_cache_options,
    normalize_ollama_cache_options,
    reject_litellm_ollama_model,
    validate_litellm_profile_options,
)


def test_canonicalize_api_base_empty_and_malformed() -> None:
    assert canonicalize_api_base(None) == ""
    assert canonicalize_api_base("") == ""
    assert canonicalize_api_base("  not-a-url  ") == "not-a-url"
    assert canonicalize_api_base("relative/path/") == "relative/path"


def test_canonicalize_api_base_strips_path_and_keeps_port() -> None:
    assert (
        canonicalize_api_base("https://api.example.com:8443/v1/")
        == "https://api.example.com:8443/v1"
    )
    assert canonicalize_api_base("http://localhost:4000") == "http://localhost:4000"


def test_validate_litellm_profile_options_accepts_clean() -> None:
    validate_litellm_profile_options(
        "standard",
        think=False,
        num_ctx=None,
        options={},
    )
    validate_litellm_profile_options(
        "standard",
        think=None,
        num_ctx=None,
        options={},
    )


def test_validate_litellm_profile_options_rejects_ollama_knobs() -> None:
    with pytest.raises(ProviderOptionsError, match="think"):
        validate_litellm_profile_options(
            "bad",
            think=True,
            num_ctx=None,
            options={},
        )
    with pytest.raises(ProviderOptionsError, match="num_ctx"):
        validate_litellm_profile_options(
            "bad",
            think=False,
            num_ctx=8192,
            options={},
        )
    with pytest.raises(ProviderOptionsError, match="temperature"):
        validate_litellm_profile_options(
            "bad",
            think=False,
            num_ctx=None,
            options={"temperature": 0.2},
        )


def test_reject_litellm_ollama_model_prefixes() -> None:
    with pytest.raises(ProviderOptionsError, match="ollama/"):
        reject_litellm_ollama_model("ollama/llama3.2", context="profile")
    with pytest.raises(ProviderOptionsError, match="routes Ollama through LiteLLM"):
        reject_litellm_ollama_model("Ollama_Chat/qwen", context="job")
    reject_litellm_ollama_model("gpt-4o-mini", context="ok")


def test_normalize_ollama_cache_options() -> None:
    out = normalize_ollama_cache_options(
        {"seed": 1},
        think="high",
        temperature=0.1,
        num_ctx=4096,
        num_predict=128,
    )
    assert out["seed"] == 1
    assert out["temperature"] == 0.1
    assert out["num_ctx"] == 4096
    assert out["num_predict"] == 128
    assert out["__rollup_think__"] == "high"

    quiet = normalize_ollama_cache_options(
        None,
        think=False,
        temperature=0.0,
        num_ctx=None,
    )
    assert quiet == {"temperature": 0.0}
    assert "__rollup_think__" not in quiet


def test_normalize_litellm_cache_options() -> None:
    out = normalize_litellm_cache_options(
        temperature=0.3,
        max_tokens=500,
        timeout_seconds=60,
        api_base="https://proxy.example/v1/",
    )
    assert out == {
        "temperature": 0.3,
        "max_tokens": 500,
        "timeout_seconds": 60,
        "api_base": "https://proxy.example/v1",
    }
    minimal = normalize_litellm_cache_options(
        temperature=0.0,
        max_tokens=None,
        timeout_seconds=None,
        api_base=None,
    )
    assert minimal == {"temperature": 0.0}


def test_cache_options_json_is_canonical() -> None:
    a = cache_options_json({"b": 2, "a": 1})
    b = cache_options_json({"a": 1, "b": 2})
    assert a == b
    assert cache_options_json(None) == cache_options_json({})
