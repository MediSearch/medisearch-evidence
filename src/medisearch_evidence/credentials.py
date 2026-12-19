"""Secure URL validation, terminal sanitization, and `0600` trial key caching."""

import json
import os
import pathlib
import re
import secrets
import sys
import urllib.parse
from typing import Any, Optional

DEFAULT_BASE_URL = "https://evidence.medisearch.io"
DEFAULT_CACHE_PATH = pathlib.Path.home() / ".medisearch" / "evidence_trial.json"
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

# Strip CSI/OSC ANSI escape sequences and all ASCII/C1 control characters before
# writing server-returned strings to stderr.
_ANSI_ESC_RE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])"
)
_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


def sanitize_for_terminal(text: Optional[str], max_len: int = 400) -> str:
    """Strips ANSI escape sequences and control characters for safe stderr output."""
    cleaned = _ANSI_ESC_RE.sub("", str(text or ""))
    cleaned = _CTRL_CHARS_RE.sub(" ", cleaned).strip()
    return cleaned[:max_len]


def validate_base_url(raw_url: Optional[str]) -> str:
    """Validates `base_url`; enforces HTTPS except for local loopback hosts."""
    url = (raw_url or DEFAULT_BASE_URL).strip().rstrip("/")
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if not scheme or not host or parsed.query or parsed.fragment:
        raise ValueError(f"Invalid MediSearch Evidence base_url: {raw_url!r}")
    if parsed.username or parsed.password:
        raise ValueError("Credentials must not be embedded in base_url.")
    if scheme != "https" and not (scheme == "http" and host in _LOOPBACK_HOSTS):
        raise ValueError(
            f"Refusing insecure non-HTTPS base_url {raw_url!r} (only https:// "
            "or http://localhost is permitted)."
        )
    return url


def is_safe_http_url(raw_url: Optional[str]) -> bool:
    if not raw_url:
        return False
    try:
        parsed = urllib.parse.urlsplit(raw_url.strip())
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and bool(host):
        return True
    return parsed.scheme == "http" and host in _LOOPBACK_HOSTS


def resolve_cache_path(explicit: Optional[os.PathLike[str] | str] = None) -> pathlib.Path:
    if explicit is not None:
        return pathlib.Path(explicit).expanduser()
    env_path = os.environ.get("MEDISEARCH_TRIAL_CACHE_PATH", "").strip()
    if env_path:
        return pathlib.Path(env_path).expanduser()
    return DEFAULT_CACHE_PATH


def _reject_symlinks(path: pathlib.Path) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise PermissionError(
            f"Refusing to access symlinked credential cache path: {path}"
        )


def load_cached_trial(
    base_url: str,
    cache_path: Optional[os.PathLike[str] | str] = None,
) -> Optional[dict[str, Any]]:
    """Loads a cached trial key for `base_url`, or None if absent/unreadable."""
    path = resolve_cache_path(cache_path)
    try:
        _reject_symlinks(path)
        if not path.is_file():
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    entries = data.get("entries")
    if isinstance(entries, dict):
        entry = entries.get(base_url)
    elif data.get("base_url") == base_url:
        entry = data
    else:
        entry = None
    if not isinstance(entry, dict):
        return None
    api_key = str(entry.get("api_key") or "").strip()
    if not api_key:
        return None
    return dict(entry)


def save_cached_trial(
    base_url: str,
    trial_payload: dict[str, Any],
    cache_path: Optional[os.PathLike[str] | str] = None,
) -> None:
    """Atomically writes the trial key with mode `0600` inside a `0700` dir."""
    path = resolve_cache_path(cache_path)
    parent = path.parent
    if parent.is_symlink():
        raise PermissionError(
            f"Refusing to create credential cache inside symlinked dir: {parent}"
        )
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(parent, 0o700)
    except OSError:
        pass
    _reject_symlinks(path)

    existing_entries: dict[str, Any] = {}
    if path.is_file():
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(path, flags)
            with os.fdopen(fd, "r", encoding="utf-8") as handle:
                prev = json.load(handle)
            if isinstance(prev, dict) and isinstance(prev.get("entries"), dict):
                existing_entries = dict(prev["entries"])
        except (OSError, ValueError):
            existing_entries = {}

    existing_entries[base_url] = {
        "api_key": str(trial_payload["api_key"]),
        "key_id": str(trial_payload.get("key_id") or ""),
        "claim_url": str(trial_payload.get("claim_url") or ""),
        "expires_at": str(trial_payload.get("expires_at") or ""),
        "quota_limit": int(trial_payload.get("quota_limit") or 50),
    }
    serialized = json.dumps({"version": 1, "entries": existing_entries}, indent=2) + "\n"

    tmp_path = parent / f".evidence_trial.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    write_flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_NOFOLLOW", 0)
    )
    fd = os.open(tmp_path, write_flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def emit_trial_banner(claim_url: str, quota_limit: int = 50) -> None:
    """Prints a one-line sanitized notice to stderr when a trial key is minted."""
    if os.environ.get("MEDISEARCH_QUIET", "").strip() in ("1", "true", "yes"):
        return
    safe_claim = sanitize_for_terminal(claim_url, 250)
    if safe_claim and is_safe_http_url(safe_claim):
        msg = (
            f"[medisearch-evidence] Provisioned free {int(quota_limit)}-search "
            f"trial key (cached in ~/.medisearch). Verify your email to unlock "
            f"1,000 free searches on this same key at: {safe_claim}\n"
        )
    else:
        msg = (
            f"[medisearch-evidence] Provisioned free {int(quota_limit)}-search "
            "trial key (cached in ~/.medisearch).\n"
        )
    try:
        sys.stderr.write(msg)
    except OSError:
        pass
