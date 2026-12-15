"""Temporary kill-switch for Reddit listing ingest.

Public JSON/RSS and browser-session cookies are routinely blocked (403) without
a working OAuth app. Ingest stays off until roadmap work lands; config and CLI
flags are preserved but ignored.
"""

from __future__ import annotations

# Flip to False when OAuth / transport fixes ship (see docs/ROADMAP.md).
REDDIT_INGEST_SUSPENDED = True

ROADMAP_ANCHOR = "docs/ROADMAP.md#reddit-ingest-resume"


def reddit_ingest_suspended() -> bool:
    return REDDIT_INGEST_SUSPENDED


def reddit_suspend_notice() -> str:
    return (
        "Reddit ingest is suspended: public listings return 403 without OAuth. "
        f"--reddit and [reddit].enabled are ignored until resume work ships "
        f"({ROADMAP_ANCHOR})."
    )