"""Typed response models for the MediSearch Evidence API."""

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass(frozen=True)
class Organization:
    code: str
    name: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> Optional["Organization"]:
        if not isinstance(data, dict) or not data.get("code"):
            return None
        return cls(code=str(data["code"]), name=data.get("name"))

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "name": self.name}


@dataclass(frozen=True)
class EvidenceSource:
    rank: int
    source_type: str
    title: str
    url: str
    citation: str
    year: Optional[int] = None
    authors: tuple[str, ...] = ()
    journal: Optional[str] = None
    organization: Optional[Organization] = None
    excerpt: Optional[str] = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EvidenceSource":
        return cls(
            rank=int(data.get("rank") or 0),
            source_type=str(data.get("source_type") or ""),
            title=str(data.get("title") or ""),
            url=str(data.get("url") or ""),
            year=int(data["year"]) if data.get("year") is not None else None,
            authors=tuple(data.get("authors") or ()),
            journal=data.get("journal"),
            organization=Organization.from_dict(data.get("organization")),
            excerpt=data.get("excerpt"),
            citation=str(data.get("citation") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "source_type": self.source_type,
            "title": self.title,
            "url": self.url,
            "year": self.year,
            "authors": list(self.authors),
            "journal": self.journal,
            "organization": self.organization.to_dict() if self.organization else None,
            "excerpt": self.excerpt,
            "citation": self.citation,
        }


@dataclass(frozen=True)
class EvidenceSearchResponse:
    request_id: str
    query: str
    result_count: int
    latency_ms: int
    results: tuple[EvidenceSource, ...] = ()
    filters_applied: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EvidenceSearchResponse":
        return cls(
            request_id=str(data.get("request_id") or ""),
            query=str(data.get("query") or ""),
            result_count=int(data.get("result_count") or 0),
            latency_ms=int(data.get("latency_ms") or 0),
            results=tuple(
                EvidenceSource.from_dict(item) for item in (data.get("results") or ())
            ),
            filters_applied=dict(data.get("filters_applied") or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "query": self.query,
            "result_count": self.result_count,
            "latency_ms": self.latency_ms,
            "filters_applied": dict(self.filters_applied),
            "results": [r.to_dict() for r in self.results],
        }

    def to_prompt_text(self) -> str:
        """Compact, citation-ready text block suitable for LLM tool outputs."""
        if not self.results:
            return f"No sources found for: {self.query!r}."
        lines = [f"{self.result_count} cited sources for: {self.query}", ""]
        for src in self.results:
            who = src.organization.code if src.organization else src.journal
            meta = [src.source_type]
            if src.year:
                meta.append(str(src.year))
            if who:
                meta.append(who)
            lines.append(f"{src.rank}. {src.title} [{' · '.join(meta)}]")
            if src.authors:
                lines.append(f"   Authors: {', '.join(src.authors)}")
            lines.append(f"   URL: {src.url}")
            if src.excerpt:
                lines.append(f"   Excerpt: {src.excerpt}")
            lines.append("")
        return "\n".join(lines).rstrip()


@dataclass(frozen=True)
class TrialKeyInfo:
    api_key: str
    key_id: str
    quota_limit: int
    quota_remaining: int
    rate_limit_per_minute: int
    expires_at: str
    claim_url: str
    claimed_quota_limit: int
    message: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TrialKeyInfo":
        return cls(
            api_key=str(data["api_key"]),
            key_id=str(data.get("key_id") or ""),
            quota_limit=int(data.get("quota_limit") or 50),
            quota_remaining=int(data.get("quota_remaining") or 50),
            rate_limit_per_minute=int(data.get("rate_limit_per_minute") or 20),
            expires_at=str(data.get("expires_at") or ""),
            claim_url=str(data.get("claim_url") or ""),
            claimed_quota_limit=int(data.get("claimed_quota_limit") or 1000),
            message=str(data.get("message") or ""),
        )
