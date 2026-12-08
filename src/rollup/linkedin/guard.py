"""Stop LinkedIn calls at a bot wall. Do not retry through one.

A wall is a deleted ``li_at``, a login/checkpoint redirect, HTTP 401/403/429/999,
or an HTML auth wall. One of those ends the run. A bad author (HTTP 400, empty
feed) does not.
"""

from __future__ import annotations

import random
import time

import requests

_WALL_LOCATION = (
    "checkpoint",
    "challenge",
    "authwall",
    "uas/login",
    "/login",
    "security",
)
_WALL_HTML = (
    "authwall",
    "security verification",
    "unusual activity",
    "let's do a quick security check",
)

_last_call = 0.0
_tripped = False


class LinkedInBotWall(RuntimeError):
    """LinkedIn asked us to stop. Further calls in this process are refused."""


def reset_guard() -> None:
    """Test helper."""
    global _last_call, _tripped
    _last_call = 0.0
    _tripped = False


def tripped() -> bool:
    return _tripped


def trip(reason: str) -> None:
    global _tripped
    _tripped = True
    raise LinkedInBotWall(reason)


def pace(min_seconds: float = 2.5, max_seconds: float = 6.0) -> None:
    """Serial gap with jitter. Clockwork delays are themselves a signal."""
    global _last_call
    now = time.monotonic()
    gap = random.uniform(min_seconds, max_seconds)
    wait = gap - (now - _last_call)
    if _last_call and wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


def _cookie_revoked(response: requests.Response) -> bool:
    blob = " ".join(response.headers.get("Set-Cookie", "").split()).lower()
    if "li_at=delete me" in blob or 'li_at="delete me"' in blob:
        return True
    return "li_at=" in blob and "max-age=0" in blob


def _html_wall(response: requests.Response) -> bool:
    ctype = (response.headers.get("Content-Type") or "").lower()
    body = response.text or ""
    if "html" not in ctype and not body.lstrip().startswith("<"):
        return False
    sample = body[:4000].lower()
    return any(token in sample for token in _WALL_HTML)


def voyager_block_reason(response: requests.Response) -> str | None:
    """Reason to stop, or None when this Voyager response is safe to parse."""
    if _cookie_revoked(response):
        return "LinkedIn deleted li_at — session revoked"
    loc = (response.headers.get("Location") or "").lower()
    if any(token in loc for token in _WALL_LOCATION):
        return "LinkedIn redirected to a login or checkpoint wall"
    if response.status_code in (401, 403, 999):
        return f"LinkedIn HTTP {response.status_code} (auth or bot wall)"
    if response.status_code == 429:
        return "LinkedIn HTTP 429 — stop rather than retry into a checkpoint"
    if response.status_code in (301, 302, 303, 307, 308):
        return "LinkedIn Voyager redirected (dead session or wall)"
    if _html_wall(response):
        return "LinkedIn returned an HTML auth wall"
    return None


def html_block_reason(response: requests.Response) -> str | None:
    """Search-page variant: a normal 200 HTML document is not a wall."""
    if _cookie_revoked(response):
        return "LinkedIn deleted li_at — session revoked"
    loc = (response.headers.get("Location") or "").lower()
    if response.status_code in (301, 302, 303, 307, 308) and any(
        token in loc for token in _WALL_LOCATION
    ):
        return "LinkedIn redirected to a login or checkpoint wall"
    if response.status_code in (401, 403, 429, 999):
        return f"LinkedIn HTTP {response.status_code} — stop"
    if response.status_code == 200 and _html_wall(response):
        return "LinkedIn returned an HTML auth wall"
    return None


def raise_if_tripped() -> None:
    if _tripped:
        raise LinkedInBotWall("LinkedIn bot wall already tripped — no further requests")
