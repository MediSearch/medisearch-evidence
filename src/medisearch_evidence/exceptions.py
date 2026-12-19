"""Exceptions raised by `medisearch-evidence`."""

import re
from typing import Any, Optional

_URL_RE = re.compile(r"https?://[^\s)\"'>]+")


def _extract_url(text: str) -> Optional[str]:
    match = _URL_RE.search(text or "")
    return match.group(0).rstrip(".,;:") if match else None


class MediSearchError(Exception):
    """Base error for MediSearch Evidence API calls."""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        code: Optional[str] = None,
        detail: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.detail = detail


class AuthenticationError(MediSearchError):
    """Raised on `401` (`missing_api_key`, `invalid_api_key`, `trial_expired`)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 401,
        code: Optional[str] = None,
        detail: Any = None,
        claim_url: Optional[str] = None,
    ) -> None:
        super().__init__(message, status_code=status_code, code=code, detail=detail)
        self.claim_url = claim_url or _extract_url(str(detail or message))


class TrialExhaustedError(MediSearchError):
    """Raised on `429` when a trial (`50`) or evaluation (`1,000`) quota is full."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 429,
        code: str = "trial_exhausted",
        detail: Any = None,
        claim_url: Optional[str] = None,
    ) -> None:
        super().__init__(message, status_code=status_code, code=code, detail=detail)
        self.claim_url = claim_url or _extract_url(str(detail or message))


class RateLimitError(MediSearchError):
    """Raised on `429` per-minute rate limiting."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 429,
        code: str = "rate_limited",
        detail: Any = None,
        retry_after: Optional[int] = None,
    ) -> None:
        super().__init__(message, status_code=status_code, code=code, detail=detail)
        self.retry_after = retry_after


class ValidationError(MediSearchError):
    """Raised on `422` invalid search parameters or unknown filter codes."""
