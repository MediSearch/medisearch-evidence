"""Sync and async Python clients for the MediSearch Evidence API."""

import os
from typing import Any, Mapping, Optional, Sequence

import httpx

from medisearch_evidence import credentials, exceptions, models

__version__ = "0.1.0"
USER_AGENT = f"medisearch-evidence-python/{__version__}"


def _build_search_payload(
    query: str,
    *,
    source_types: Optional[Sequence[str]] = None,
    study_types: Optional[Sequence[str]] = None,
    specialties: Optional[Sequence[str]] = None,
    languages: Optional[Sequence[str]] = None,
    organizations: Optional[Sequence[str]] = None,
    year_start: Optional[int] = None,
    year_end: Optional[int] = None,
    guideline_countries: Optional[Sequence[str]] = None,
    guideline_include_reference_bodies: Optional[bool] = None,
    drug_label_countries: Optional[Sequence[str]] = None,
    filters: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    merged_filters: dict[str, Any] = dict(filters) if filters else {}
    if year_start is not None:
        merged_filters["year_start"] = year_start
    if year_end is not None:
        merged_filters["year_end"] = year_end
    if source_types is not None:
        merged_filters["source_types"] = list(source_types)
    if study_types is not None:
        merged_filters["study_types"] = list(study_types)
    if specialties is not None:
        merged_filters["specialties"] = list(specialties)
    if languages is not None:
        merged_filters["languages"] = list(languages)
    if organizations is not None:
        merged_filters["organizations"] = list(organizations)
    if guideline_countries is not None or guideline_include_reference_bodies is not None:
        gl = dict(merged_filters.get("guideline") or {})
        if guideline_countries is not None:
            gl["countries"] = list(guideline_countries)
        if guideline_include_reference_bodies is not None:
            gl["include_reference_bodies"] = bool(guideline_include_reference_bodies)
        merged_filters["guideline"] = gl
    if drug_label_countries is not None:
        di = dict(merged_filters.get("drug_information") or {})
        di["countries"] = list(drug_label_countries)
        merged_filters["drug_information"] = di

    payload: dict[str, Any] = {"query": query}
    if merged_filters:
        payload["filters"] = merged_filters
    return payload


def _raise_for_error(response: httpx.Response) -> None:
    if 200 <= response.status_code < 300:
        return
    try:
        body = response.json()
    except ValueError:
        body = {}
    code = str(body.get("error") or f"http_{response.status_code}")
    detail = body.get("detail")
    msg = credentials.sanitize_for_terminal(
        str(detail if detail is not None else response.text or code), 600
    )

    if response.status_code == 401:
        raise exceptions.AuthenticationError(
            msg, status_code=401, code=code, detail=detail
        )
    if response.status_code == 422:
        raise exceptions.ValidationError(
            msg, status_code=422, code=code, detail=detail
        )
    if response.status_code == 429:
        if code in ("trial_exhausted", "quota_exhausted"):
            raise exceptions.TrialExhaustedError(
                msg, status_code=429, code=code, detail=detail
            )
        retry_hdr = response.headers.get("retry-after", "")
        retry_after = int(retry_hdr) if retry_hdr.isdigit() else None
        raise exceptions.RateLimitError(
            msg,
            status_code=429,
            code=code,
            detail=detail,
            retry_after=retry_after,
        )
    raise exceptions.MediSearchError(
        msg, status_code=response.status_code, code=code, detail=detail
    )


class EvidenceClient:
    """Synchronous client for `https://evidence.medisearch.io`.

    When `api_key` and `MEDISEARCH_API_KEY` are both unset and `auto_trial=True`
    (the default), the client automatically provisions a free 50-search trial
    key via `POST /v1/trial`, caches it with `0600` permissions in
    `~/.medisearch/evidence_trial.json`, and prints the `claim_url` (where
    verifying your work email upgrades the same key in-place to 1,000 searches)
    to `stderr`.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        timeout: float = 60.0,
        auto_trial: bool = True,
        cache_path: Optional[os.PathLike[str] | str] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        raw_url = (
            base_url
            or os.environ.get("MEDISEARCH_EVIDENCE_BASE_URL")
            or credentials.DEFAULT_BASE_URL
        )
        self.base_url = credentials.validate_base_url(raw_url)
        env_key = (
            os.environ.get("MEDISEARCH_API_KEY")
            or os.environ.get("MEDISEARCH_EVIDENCE_API_KEY")
            or ""
        ).strip()
        self._explicit_key = (api_key or "").strip() or env_key or None
        self._resolved_key: Optional[str] = self._explicit_key
        self._auto_trial = auto_trial
        self._cache_path = cache_path
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "EvidenceClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def create_trial_key(
        self,
        *,
        use_case: Optional[str] = None,
        save_to_cache: bool = True,
    ) -> models.TrialKeyInfo:
        payload: dict[str, Any] = {"client": USER_AGENT}
        if use_case:
            payload["use_case"] = use_case[:500]
        resp = self._client.post(f"{self.base_url}/v1/trial", json=payload)
        _raise_for_error(resp)
        data = resp.json()
        info = models.TrialKeyInfo.from_dict(data)
        if save_to_cache:
            try:
                credentials.save_cached_trial(self.base_url, data, self._cache_path)
            except OSError:
                pass
        credentials.emit_trial_banner(info.claim_url, info.quota_limit)
        return info

    def _ensure_key(self) -> str:
        if self._resolved_key:
            return self._resolved_key
        cached = credentials.load_cached_trial(self.base_url, self._cache_path)
        if cached and cached.get("api_key"):
            self._resolved_key = str(cached["api_key"])
            return self._resolved_key
        if not self._auto_trial:
            raise exceptions.AuthenticationError(
                "No API key configured. Pass `api_key=...`, set "
                "`MEDISEARCH_API_KEY`, or enable `auto_trial=True`."
            )
        info = self.create_trial_key(save_to_cache=True)
        self._resolved_key = info.api_key
        return self._resolved_key

    def search(
        self,
        query: str,
        *,
        source_types: Optional[Sequence[str]] = None,
        study_types: Optional[Sequence[str]] = None,
        specialties: Optional[Sequence[str]] = None,
        languages: Optional[Sequence[str]] = None,
        organizations: Optional[Sequence[str]] = None,
        year_start: Optional[int] = None,
        year_end: Optional[int] = None,
        guideline_countries: Optional[Sequence[str]] = None,
        guideline_include_reference_bodies: Optional[bool] = None,
        drug_label_countries: Optional[Sequence[str]] = None,
        filters: Optional[Mapping[str, Any]] = None,
    ) -> models.EvidenceSearchResponse:
        key = self._ensure_key()
        payload = _build_search_payload(
            query,
            source_types=source_types,
            study_types=study_types,
            specialties=specialties,
            languages=languages,
            organizations=organizations,
            year_start=year_start,
            year_end=year_end,
            guideline_countries=guideline_countries,
            guideline_include_reference_bodies=guideline_include_reference_bodies,
            drug_label_countries=drug_label_countries,
            filters=filters,
        )
        resp = self._client.post(
            f"{self.base_url}/v1/evidence/search",
            json=payload,
            headers={"Authorization": f"Bearer {key}"},
        )
        _raise_for_error(resp)
        return models.EvidenceSearchResponse.from_dict(resp.json())

    def list_filters(self) -> dict[str, Any]:
        resp = self._client.get(f"{self.base_url}/v1/filters")
        _raise_for_error(resp)
        return dict(resp.json())

    def search_organizations(
        self,
        query: Optional[str] = None,
        *,
        country: Optional[str] = None,
        region: Optional[str] = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if query:
            params["q"] = query
        if country:
            params["country"] = country
        if region:
            params["region"] = region
        resp = self._client.get(
            f"{self.base_url}/v1/filters/organizations", params=params
        )
        _raise_for_error(resp)
        return dict(resp.json())


class AsyncEvidenceClient:
    """Asynchronous client for `https://evidence.medisearch.io`."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        timeout: float = 60.0,
        auto_trial: bool = True,
        cache_path: Optional[os.PathLike[str] | str] = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        raw_url = (
            base_url
            or os.environ.get("MEDISEARCH_EVIDENCE_BASE_URL")
            or credentials.DEFAULT_BASE_URL
        )
        self.base_url = credentials.validate_base_url(raw_url)
        env_key = (
            os.environ.get("MEDISEARCH_API_KEY")
            or os.environ.get("MEDISEARCH_EVIDENCE_API_KEY")
            or ""
        ).strip()
        self._explicit_key = (api_key or "").strip() or env_key or None
        self._resolved_key: Optional[str] = self._explicit_key
        self._auto_trial = auto_trial
        self._cache_path = cache_path
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> "AsyncEvidenceClient":
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.aclose()

    async def create_trial_key(
        self,
        *,
        use_case: Optional[str] = None,
        save_to_cache: bool = True,
    ) -> models.TrialKeyInfo:
        payload: dict[str, Any] = {"client": USER_AGENT}
        if use_case:
            payload["use_case"] = use_case[:500]
        resp = await self._client.post(f"{self.base_url}/v1/trial", json=payload)
        _raise_for_error(resp)
        data = resp.json()
        info = models.TrialKeyInfo.from_dict(data)
        if save_to_cache:
            try:
                credentials.save_cached_trial(self.base_url, data, self._cache_path)
            except OSError:
                pass
        credentials.emit_trial_banner(info.claim_url, info.quota_limit)
        return info

    async def _ensure_key(self) -> str:
        if self._resolved_key:
            return self._resolved_key
        cached = credentials.load_cached_trial(self.base_url, self._cache_path)
        if cached and cached.get("api_key"):
            self._resolved_key = str(cached["api_key"])
            return self._resolved_key
        if not self._auto_trial:
            raise exceptions.AuthenticationError(
                "No API key configured. Pass `api_key=...`, set "
                "`MEDISEARCH_API_KEY`, or enable `auto_trial=True`."
            )
        info = await self.create_trial_key(save_to_cache=True)
        self._resolved_key = info.api_key
        return self._resolved_key

    async def search(
        self,
        query: str,
        *,
        source_types: Optional[Sequence[str]] = None,
        study_types: Optional[Sequence[str]] = None,
        specialties: Optional[Sequence[str]] = None,
        languages: Optional[Sequence[str]] = None,
        organizations: Optional[Sequence[str]] = None,
        year_start: Optional[int] = None,
        year_end: Optional[int] = None,
        guideline_countries: Optional[Sequence[str]] = None,
        guideline_include_reference_bodies: Optional[bool] = None,
        drug_label_countries: Optional[Sequence[str]] = None,
        filters: Optional[Mapping[str, Any]] = None,
    ) -> models.EvidenceSearchResponse:
        key = await self._ensure_key()
        payload = _build_search_payload(
            query,
            source_types=source_types,
            study_types=study_types,
            specialties=specialties,
            languages=languages,
            organizations=organizations,
            year_start=year_start,
            year_end=year_end,
            guideline_countries=guideline_countries,
            guideline_include_reference_bodies=guideline_include_reference_bodies,
            drug_label_countries=drug_label_countries,
            filters=filters,
        )
        resp = await self._client.post(
            f"{self.base_url}/v1/evidence/search",
            json=payload,
            headers={"Authorization": f"Bearer {key}"},
        )
        _raise_for_error(resp)
        return models.EvidenceSearchResponse.from_dict(resp.json())

    async def list_filters(self) -> dict[str, Any]:
        resp = await self._client.get(f"{self.base_url}/v1/filters")
        _raise_for_error(resp)
        return dict(resp.json())

    async def search_organizations(
        self,
        query: Optional[str] = None,
        *,
        country: Optional[str] = None,
        region: Optional[str] = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if query:
            params["q"] = query
        if country:
            params["country"] = country
        if region:
            params["region"] = region
        resp = await self._client.get(
            f"{self.base_url}/v1/filters/organizations", params=params
        )
        _raise_for_error(resp)
        return dict(resp.json())


def search(query: str, **kwargs: Any) -> models.EvidenceSearchResponse:
    """One-line convenience wrapper around `EvidenceClient().search(...)`."""
    client_kwargs: dict[str, Any] = {}
    for key in (
        "api_key",
        "base_url",
        "timeout",
        "auto_trial",
        "cache_path",
        "http_client",
    ):
        if key in kwargs:
            client_kwargs[key] = kwargs.pop(key)
    with EvidenceClient(**client_kwargs) as client:
        return client.search(query, **kwargs)
