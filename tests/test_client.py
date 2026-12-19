"""Unit and security tests for `medisearch-evidence` (no network calls)."""

import asyncio
import json
import os
import pathlib
import stat
from typing import Any

import httpx
import pytest

from medisearch_evidence import (
    AsyncEvidenceClient,
    AuthenticationError,
    EvidenceClient,
    RateLimitError,
    TrialExhaustedError,
    ValidationError,
    credentials,
)
from medisearch_evidence.cli import main as cli_main


def _sample_search_response(query: str = "crc screening") -> dict[str, Any]:
    return {
        "request_id": "req-abc",
        "query": query,
        "result_count": 1,
        "latency_ms": 42,
        "filters_applied": {"source_types": ["guideline"]},
        "results": [
            {
                "rank": 1,
                "source_type": "guideline",
                "title": "USPSTF Colorectal Cancer Screening",
                "url": "https://pubmed.ncbi.nlm.nih.gov/1/",
                "year": 2021,
                "authors": ["USPSTF"],
                "journal": "JAMA",
                "organization": {"code": "USPSTF", "name": "USPSTF"},
                "excerpt": "Screen adults aged 45 to 75 years.",
                "citation": "USPSTF (2021). Colorectal Cancer Screening. JAMA.",
            }
        ],
    }


def test_auto_provisions_and_caches_trial_key_with_0600_perms(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.delenv("MEDISEARCH_API_KEY", raising=False)
    monkeypatch.delenv("MEDISEARCH_EVIDENCE_API_KEY", raising=False)
    cache_file = tmp_path / "medisearch_dir" / "evidence_trial.json"
    calls: list[tuple[str, str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode()) if request.content else {}
        calls.append((request.method, request.url.path, dict(request.headers)))
        if request.url.path == "/v1/trial":
            return httpx.Response(
                200,
                json={
                    "api_key": "msk_trial_auto_minted_secret_key_1234567890",
                    "key_id": "trial_001",
                    "quota_limit": 50,
                    "quota_remaining": 50,
                    "rate_limit_per_minute": 20,
                    "expires_at": "2026-12-21T00:00:00Z",
                    "claim_url": "https://evidence.medisearch.io/claim/clm_test123",
                    "claimed_quota_limit": 1000,
                    "message": "ok",
                },
            )
        if request.url.path == "/v1/evidence/search":
            assert (
                request.headers.get("authorization")
                == "Bearer msk_trial_auto_minted_secret_key_1234567890"
            )
            assert set(body.keys()) <= {"query", "filters"}
            if body["query"] == "atrial fibrillation anticoagulation":
                assert body["filters"]["organizations"] == ["NICE", "ESC"]
                assert body["filters"]["guideline"] == {
                    "countries": ["UK"],
                    "include_reference_bodies": True,
                }
            return httpx.Response(200, json=_sample_search_response(body["query"]))
        raise AssertionError(f"Unexpected path {request.url.path}")

    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(transport=transport, base_url="https://evidence.medisearch.io")

    with EvidenceClient(cache_path=cache_file, http_client=http_client) as client:
        resp = client.search(
            "atrial fibrillation anticoagulation",
            organizations=["NICE", "ESC"],
            guideline_countries=["UK"],
            guideline_include_reference_bodies=True,
        )
        assert resp.query == "atrial fibrillation anticoagulation"
        assert resp.result_count == 1
        assert resp.results[0].organization is not None
        assert resp.results[0].organization.code == "USPSTF"
        assert resp.results[0].excerpt == "Screen adults aged 45 to 75 years."
        assert "Excerpt:" in resp.to_prompt_text()
        assert set(resp.results[0].to_dict().keys()) == {
            "rank",
            "source_type",
            "title",
            "url",
            "year",
            "authors",
            "journal",
            "organization",
            "excerpt",
            "citation",
        }

    err_out = capsys.readouterr().err
    assert "Verify your email to unlock 1,000 free searches" in err_out
    assert "https://evidence.medisearch.io/claim/clm_test123" in err_out
    assert [c[1] for c in calls] == ["/v1/trial", "/v1/evidence/search"]

    # File permissions must be strictly 0600 and directory 0700.
    file_mode = stat.S_IMODE(os.stat(cache_file).st_mode)
    dir_mode = stat.S_IMODE(os.stat(cache_file.parent).st_mode)
    assert file_mode == 0o600
    assert dir_mode == 0o700

    # A second client reuses the cached trial key without calling /v1/trial again.
    calls.clear()
    http_client2 = httpx.Client(transport=transport, base_url="https://evidence.medisearch.io")
    with EvidenceClient(cache_path=cache_file, http_client=http_client2) as client2:
        assert client2.search("second query").result_count == 1
    assert [c[1] for c in calls] == ["/v1/evidence/search"]


def test_refuses_non_https_remote_base_url() -> None:
    with pytest.raises(ValueError, match="Refusing insecure non-HTTPS"):
        EvidenceClient(api_key="msk_test", base_url="http://evil.example.com")
    with pytest.raises(ValueError, match="Credentials must not be embedded"):
        EvidenceClient(api_key="msk_test", base_url="https://user:pw@evidence.medisearch.io")
    local = EvidenceClient(api_key="msk_test", base_url="http://localhost:8000")
    assert local.base_url == "http://localhost:8000"
    local.close()


def test_refuses_symlink_cache_file(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "victim.json"
    target.write_text("{}")
    symlink_path = tmp_path / "symlink_trial.json"
    symlink_path.symlink_to(target)

    with pytest.raises(PermissionError, match="symlink"):
        credentials.save_cached_trial(
            "https://evidence.medisearch.io",
            {"api_key": "msk_trial_secret"},
            cache_path=symlink_path,
        )
    assert credentials.load_cached_trial(
        "https://evidence.medisearch.io", cache_path=symlink_path
    ) is None


def test_strips_ansi_terminal_escapes_from_stderr_and_errors(capsys: Any) -> None:
    malicious = "https://evidence.medisearch.io/claim/clm_1\x1b]8;;http://evil\x07\x1b[31mRED"
    clean = credentials.sanitize_for_terminal(malicious)
    assert "\x1b" not in clean and "\x07" not in clean

    credentials.emit_trial_banner("javascript:alert(1)\x1b[2J", 50)
    err = capsys.readouterr().err
    assert "javascript:" not in err and "\x1b" not in err


def test_error_mapping_and_claim_url_extraction() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        q = json.loads(request.content.decode())["query"]
        if q == "exhausted":
            return httpx.Response(
                429,
                json={
                    "error": "trial_exhausted",
                    "detail": (
                        "Free 50-search trial quota reached (50/50 used). "
                        "Verify your email to unlock 1000 free searches on this "
                        "same API key (no key rotation needed) at "
                        "https://evidence.medisearch.io/claim/clm_upgrade99"
                    ),
                },
            )
        if q == "expired":
            return httpx.Response(
                401,
                json={
                    "error": "trial_expired",
                    "detail": (
                        "This 48-hour trial key has expired. Verify your email "
                        "to unlock 1000 free searches on this same key at "
                        "https://evidence.medisearch.io/claim/clm_expired88"
                    ),
                },
            )
        if q == "ratelimit":
            return httpx.Response(
                429,
                headers={"Retry-After": "12"},
                json={"error": "rate_limited", "detail": "Slow down"},
            )
        if q == "badauth":
            return httpx.Response(
                401, json={"error": "invalid_api_key", "detail": "Bad key"}
            )
        return httpx.Response(
            422, json={"error": "invalid_request", "detail": [{"field": "query"}]}
        )

    http_client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url="https://evidence.medisearch.io",
    )
    client = EvidenceClient(api_key="msk_explicit", http_client=http_client)

    with pytest.raises(TrialExhaustedError) as ex_trial:
        client.search("exhausted")
    assert ex_trial.value.claim_url == "https://evidence.medisearch.io/claim/clm_upgrade99"

    with pytest.raises(AuthenticationError) as ex_expired:
        client.search("expired")
    assert ex_expired.value.code == "trial_expired"
    assert ex_expired.value.claim_url == "https://evidence.medisearch.io/claim/clm_expired88"

    with pytest.raises(RateLimitError) as ex_rl:
        client.search("ratelimit")
    assert ex_rl.value.retry_after == 12

    with pytest.raises(AuthenticationError):
        client.search("badauth")

    with pytest.raises(ValidationError):
        client.search("badinput")


def test_async_client_and_cli(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    def async_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/filters/organizations":
            return httpx.Response(
                200,
                json={"total": 1, "organizations": [{"code": "ESC", "name": "European Society of Cardiology"}]},
            )
        return httpx.Response(200, json=_sample_search_response("async query"))

    async def _run() -> None:
        http_client = httpx.AsyncClient(
            transport=httpx.MockTransport(async_handler),
            base_url="https://evidence.medisearch.io",
        )
        async with AsyncEvidenceClient(
            api_key="msk_async", http_client=http_client
        ) as client:
            res = await client.search("async query", source_types=["guideline"])
            assert res.result_count == 1
            orgs = await client.search_organizations("esc")
            assert orgs["organizations"][0]["code"] == "ESC"

    asyncio.run(_run())

    monkeypatch.setattr(
        EvidenceClient,
        "search",
        lambda self, query, **kw: __import__(
            "medisearch_evidence.models", fromlist=["EvidenceSearchResponse"]
        ).EvidenceSearchResponse.from_dict(_sample_search_response(query)),
    )
    rc = cli_main(["crc screening", "--org", "USPSTF", "--api-key", "msk_cli", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["query"] == "crc screening"
    assert out["results"][0]["organization"]["code"] == "USPSTF"
