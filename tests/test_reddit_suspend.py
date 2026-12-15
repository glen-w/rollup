"""Reddit ingest kill-switch."""

from __future__ import annotations

from pathlib import Path

from rollup.config import DEFAULT_NEWSLETTER_ROOT, Config
from rollup.reddit.config import RedditConfig, RedditSub
from rollup.reddit.suspend import reddit_ingest_suspended


def test_reddit_ingest_suspended_blocks_network_flag() -> None:
    assert reddit_ingest_suspended()
    cfg = Config(
        root=DEFAULT_NEWSLETTER_ROOT,
        mail_root=DEFAULT_NEWSLETTER_ROOT.parent,
        output_dir=Path("/tmp/rollup-test-out"),
        state_dir=Path("/tmp/rollup-test-state"),
        log_dir=Path("/tmp/rollup-test-log"),
        lookback_days=7,
        folders_include=(),
        folders_exclude=(),
        no_ollama=True,
        include_seen_undated=False,
        rebuild_summaries=False,
        max_body_chars=1000,
        max_chars_for_llm=1000,
        max_display_links=8,
        ollama_url="http://localhost:11434/api/generate",
        ollama_model="llama3.2:3b",
        allow_remote_ollama=False,
        summary_profile=None,
        summary_variants=(),
        summary_type_routing=None,
        summary_profile_set_path=None,
        export_summary_profile_set_path=None,
        list_summary_profiles=False,
        list_newsletter_types=False,
        summary_routing_report=False,
        no_reddit=False,
        reddit=RedditConfig(
            enabled=True,
            subs={"python": RedditSub(name="python", enabled=True)},
        ),
    )
    assert cfg.reddit_requested is True
    assert cfg.reddit_enabled is False