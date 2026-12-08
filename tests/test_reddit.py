"""Tests for Reddit digest integration (no live network)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from rollup.grouping import apply_grouping
from rollup.models import ClassifiedMessage, DigestEntry
from rollup.pipeline import (
    DiscoveryResult,
    ParseCounts,
    ParseResult,
    evaluate_no_input,
    merge_reddit_parse,
    stage_parse_reddit,
)
from rollup.reddit.config import (
    RedditConfig,
    RedditSub,
    folder_name_for_sub,
    normalize_sub_name,
    parse_reddit_config,
)
from rollup.reddit.fetch import (
    SUB_FETCH_BACKOFF_SECONDS,
    FixtureRedditClient,
    fetch_posts_for_subs,
    format_reddit_duration,
    posts_from_json,
    posts_from_rss,
    reddit_fetch_eta_log_line,
    reddit_fetch_eta_phrase,
    reddit_fetch_wait_seconds,
)
from rollup.reddit.models import RedditPost
from rollup.reddit.parse import reddit_post_to_parsed_message, reddit_source_key
from rollup.reddit.session import (
    RedditNotFoundError,
    build_json_url,
    build_rss_url,
    format_http_error,
    rss_sort_path,
)
from rollup.run_options import GroupingConfig
from rollup.state import SCHEMA_VERSION, get_schema_version, init_db

FIXTURES = Path(__file__).parent / "fixtures" / "reddit"


def _entry(post: RedditPost, *, layout: str = "feed") -> DigestEntry:
    parsed = reddit_post_to_parsed_message(
        post, layout=layout, max_body_chars=50_000
    )
    return DigestEntry(
        classified=ClassifiedMessage(
            parsed=parsed,
            newsletter_type="short_update",
            classification_scores=(),
        ),
        summary=None,
        summary_source="none",
    )


def test_parse_reddit_config() -> None:
    raw = {
        "enabled": True,
        "layout": "feed",
        "sort": "hot",
        "limit": 10,
        "mode": "summary",
        "subs": {
            "python": {"enabled": True},
            "machinelearning": {"enabled": True, "mode": "posts", "limit": 5},
        },
    }
    cfg = parse_reddit_config(raw, path=Path("t.toml"))
    assert cfg.enabled is True
    assert cfg.subs["python"].enabled is True
    assert cfg.subs["machinelearning"].mode == "posts"
    assert cfg.subs["machinelearning"].resolved_limit(10) == 5


def test_normalize_sub_name() -> None:
    assert normalize_sub_name("Python") == "python"
    assert normalize_sub_name("r/machinelearning") == "machinelearning"
    assert normalize_sub_name("raspberry_pi") == "raspberry_pi"
    assert normalize_sub_name("r/raspberry_pi") == "raspberry_pi"
    assert normalize_sub_name("R/Rust") == "rust"
    assert normalize_sub_name("rust") == "rust"
    assert normalize_sub_name("") is None
    assert normalize_sub_name("bad/name") is None


def test_reddit_fetch_wait_estimate() -> None:
    assert reddit_fetch_wait_seconds(0) == 0.0
    assert reddit_fetch_wait_seconds(1) == 0.0
    assert reddit_fetch_wait_seconds(2) == SUB_FETCH_BACKOFF_SECONDS
    assert reddit_fetch_wait_seconds(28) == 27 * SUB_FETCH_BACKOFF_SECONDS
    assert reddit_fetch_eta_phrase(0) is None
    assert reddit_fetch_eta_phrase(1) is None
    assert reddit_fetch_eta_phrase(2) == "about 1 min"
    assert reddit_fetch_eta_phrase(28) == "about 32 min"
    assert format_reddit_duration(0) == "a few seconds"
    assert format_reddit_duration(6930) == "about 1 h 56 min"
    line = reddit_fetch_eta_log_line(28)
    assert line.startswith("Fetching Reddit: 28 subs, about 32 min")
    assert "70s between subs" in line


def test_parse_reddit_config_preserves_r_prefix_subs() -> None:
    raw = {
        "enabled": True,
        "subs": {
            "raspberry_pi": {"enabled": True},
            "rust": {"enabled": True},
        },
    }
    cfg = parse_reddit_config(raw, path=Path("t.toml"))
    assert "raspberry_pi" in cfg.subs
    assert cfg.subs["raspberry_pi"].name == "raspberry_pi"
    assert cfg.subs["rust"].name == "rust"
    assert "aspberry_pi" not in cfg.subs


def test_folder_name_feed_vs_per_source() -> None:
    assert folder_name_for_sub("python", layout="feed") == "reddit:feed"
    assert folder_name_for_sub("python", layout="per_source") == "reddit:python"


def test_rss_sort_mapping() -> None:
    assert rss_sort_path("hot") == "hot"
    assert rss_sort_path("rising") == "hot"
    assert build_rss_url("python", "top", time_filter="week").endswith("t=week")


def test_fixture_rss_parse() -> None:
    xml = FIXTURES.joinpath("hot.rss").read_text(encoding="utf-8")
    posts = posts_from_rss(xml, subreddit="python")
    assert len(posts) == 2
    assert posts[0].title.startswith("What's new")
    assert posts[0].post_id == "abc123"
    assert posts[0].author == "guido_fan"
    assert posts[0].selftext


def test_fixture_json_parse() -> None:
    raw = FIXTURES.joinpath("listing_hot.json").read_text(encoding="utf-8")
    posts = posts_from_json(raw, subreddit="python")
    assert len(posts) == 2
    assert posts[0].post_id == "abc123"
    assert posts[0].title.startswith("What's new")
    assert posts[0].score == 420
    assert posts[1].is_self is False
    assert "limit=10" in build_json_url("python", "hot", limit=10)


def test_format_http_error_includes_content_type() -> None:
    class _Resp:
        status_code = 429
        text = ""
        headers = {"Content-Type": "text/html", "Retry-After": "42"}

    msg = format_http_error(_Resp(), label="Reddit JSON r/foo/hot")  # type: ignore[arg-type]
    assert "429" in msg
    assert "text/html" in msg
    assert "retry-after=42" in msg


def test_ensure_listing_body_rejects_html_login_wall() -> None:
    from rollup.reddit.session import _ensure_listing_body

    class _Resp:
        status_code = 200
        text = "<!DOCTYPE html><html><body>login</body></html>"
        headers = {"Content-Type": "text/html; charset=utf-8"}

    import pytest

    from rollup.reddit.session import RedditSessionError

    with pytest.raises(RedditSessionError) as exc:
        _ensure_listing_body("rss", _Resp(), label="Reddit old RSS r/foo/hot")  # type: ignore[arg-type]
    assert exc.value.retriable is True


def test_fixture_fetch_posts_for_subs() -> None:
    client = FixtureRedditClient(FIXTURES)
    cfg = RedditConfig(enabled=True, sort="hot", limit=10)
    subs = (RedditSub(name="python", enabled=True),)
    result, failures = fetch_posts_for_subs(
        subs,
        config=cfg,
        lookback_days=3650,
        client=client,
    )
    assert failures == []
    assert len(result["python"]) == 2


def test_fetch_posts_for_subs_logs_eta(caplog, monkeypatch) -> None:
    monkeypatch.setattr("rollup.reddit.fetch.time.sleep", lambda _s: None)
    caplog.set_level("INFO", logger="rollup.reddit.fetch")
    client = FixtureRedditClient(FIXTURES)
    cfg = RedditConfig(enabled=True, sort="hot", limit=10)
    subs = (
        RedditSub(name="python", enabled=True),
        RedditSub(name="rust", enabled=True),
    )
    fetch_posts_for_subs(subs, config=cfg, lookback_days=7, client=client)
    text = caplog.text
    assert "Fetching Reddit: 2 subs, about 1 min" in text
    assert "Reddit [1/2] r/python (about 1 min remaining)" in text
    assert "Reddit [2/2] r/rust" in text


def test_rss_window_filter() -> None:
    client = FixtureRedditClient(FIXTURES)
    cfg = RedditConfig(enabled=True, sort="hot", limit=10)
    subs = (RedditSub(name="python", enabled=True),)
    window_start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    window_end = datetime(2025, 1, 2, tzinfo=timezone.utc)
    result, failures = fetch_posts_for_subs(
        subs,
        config=cfg,
        lookback_days=7,
        client=client,
        window_start=window_start,
        window_end=window_end,
    )
    assert failures == []
    assert len(result["python"]) == 1
    assert result["python"][0].post_id == "abc123"


def test_reddit_source_key() -> None:
    assert reddit_source_key("Python") == "reddit:sub:python"


def test_grouping_summary_mode_feed() -> None:
    post = RedditPost(
        post_id="abc",
        subreddit="python",
        title="Hello",
        selftext="body",
        author="user",
        permalink="https://reddit.com/r/python/comments/abc",
        url="https://reddit.com/r/python/comments/abc",
        score=10,
        num_comments=1,
        created_at=datetime.now(timezone.utc),
    )
    cfg = RedditConfig(
        enabled=True,
        mode="summary",
        subs={"python": RedditSub(name="python", enabled=True)},
    )
    result = apply_grouping(
        (_entry(post),),
        (),
        GroupingConfig(enabled=False),
        reddit_config=cfg,
    )
    assert len(result.groups) == 1
    assert result.groups[0].group_type == "subreddit_digest"
    assert result.groups[0].group_summary


def test_grouping_posts_mode() -> None:
    post = RedditPost(
        post_id="abc",
        subreddit="python",
        title="Hello",
        selftext="body",
        author="user",
        permalink="https://reddit.com/r/python/comments/abc",
        url="https://reddit.com/r/python/comments/abc",
        score=10,
        num_comments=1,
        created_at=datetime.now(timezone.utc),
    )
    cfg = RedditConfig(
        enabled=True,
        mode="posts",
        subs={"python": RedditSub(name="python", enabled=True)},
    )
    result = apply_grouping(
        (_entry(post),),
        (),
        GroupingConfig(enabled=False),
        reddit_config=cfg,
    )
    assert result.groups == ()
    assert len(result.dated_items) == 1


def test_stage_parse_reddit_dry_run() -> None:
    cfg = RedditConfig(
        enabled=True,
        subs={"python": RedditSub(name="python", enabled=True)},
    )
    from rollup.config import Config

    config = Config(
        root=Path("."),
        mail_root=Path("."),
        output_dir=Path("/tmp/out"),
        state_dir=Path("/tmp/state"),
        log_dir=Path("/tmp/logs"),
        lookback_days=7,
        folders_include=(),
        folders_exclude=(),
        no_ollama=True,
        include_seen_undated=False,
        rebuild_summaries=False,
        max_body_chars=10_000,
        max_chars_for_llm=5_000,
        max_display_links=8,
        ollama_url="http://localhost:11434/api/generate",
        ollama_model="test",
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
        reddit=cfg,
    )
    msgs, warnings, degraded = stage_parse_reddit(
        config,
        (RedditSub(name="python", enabled=True),),
        dry_run=True,
    )
    assert msgs == []
    assert any(w.code == "reddit_dry_run" for w in warnings)
    assert degraded is False


def test_stage_parse_reddit_dry_run_includes_eta() -> None:
    cfg = RedditConfig(
        enabled=True,
        subs={
            "python": RedditSub(name="python", enabled=True),
            "rust": RedditSub(name="rust", enabled=True),
        },
    )
    from rollup.config import Config

    config = Config(
        root=Path("."),
        mail_root=Path("."),
        output_dir=Path("/tmp/out"),
        state_dir=Path("/tmp/state"),
        log_dir=Path("/tmp/logs"),
        lookback_days=7,
        folders_include=(),
        folders_exclude=(),
        no_ollama=True,
        include_seen_undated=False,
        rebuild_summaries=False,
        max_body_chars=10_000,
        max_chars_for_llm=5_000,
        max_display_links=8,
        ollama_url="http://localhost:11434/api/generate",
        ollama_model="test",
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
        reddit=cfg,
    )
    _msgs, warnings, _degraded = stage_parse_reddit(
        config,
        (
            RedditSub(name="python", enabled=True),
            RedditSub(name="rust", enabled=True),
        ),
        dry_run=True,
    )
    assert any(
        "about 1 min" in w.message and "2 Reddit subs" in w.message for w in warnings
    )


def test_stage_parse_reddit_fixture_client() -> None:
    cfg = RedditConfig(
        enabled=True,
        subs={"python": RedditSub(name="python", enabled=True)},
    )
    from rollup.config import Config

    config = Config(
        root=Path("."),
        mail_root=Path("."),
        output_dir=Path("/tmp/out"),
        state_dir=Path("/tmp/state"),
        log_dir=Path("/tmp/logs"),
        lookback_days=3650,
        folders_include=(),
        folders_exclude=(),
        no_ollama=True,
        include_seen_undated=False,
        rebuild_summaries=False,
        max_body_chars=10_000,
        max_chars_for_llm=5_000,
        max_display_links=8,
        ollama_url="http://localhost:11434/api/generate",
        ollama_model="test",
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
        reddit=cfg,
    )
    client = FixtureRedditClient(FIXTURES)
    msgs, warnings, degraded = stage_parse_reddit(
        config,
        (RedditSub(name="python", enabled=True),),
        dry_run=False,
        client=client,
        generated_at=datetime(2025, 6, 1, tzinfo=timezone.utc),
    )
    assert len(msgs) == 2
    assert not any(w.code == "reddit_fetch_failed" for w in warnings)
    assert degraded is False


def test_merge_reddit_parse() -> None:
    base = ParseResult(
        messages=(),
        counts=ParseCounts(messages_seen=0, messages_parsed=0),
    )
    post = RedditPost(
        post_id="x",
        subreddit="python",
        title="t",
        selftext="b",
        author="u",
        permalink="https://reddit.com/x",
        url="https://reddit.com/x",
        score=1,
        num_comments=0,
        created_at=None,
    )
    msg = reddit_post_to_parsed_message(post, layout="feed", max_body_chars=1000)
    merged = merge_reddit_parse(base, [msg], [])
    assert len(merged.messages) == 1


def test_evaluate_no_input_reddit_only_failure() -> None:
    from rollup.pipeline import StageWarning

    discovery = DiscoveryResult(
        folders=(), reddit_subs=(RedditSub(name="python", enabled=True),)
    )
    parse = ParseResult(
        messages=(),
        counts=ParseCounts(messages_seen=0, messages_parsed=0),
        warnings=(StageWarning(code="reddit_fetch_failed", message="fail"),),
    )
    reason = evaluate_no_input(folders_include=(), discovery=discovery, parse=parse)
    assert reason is not None
    assert "Reddit" in reason


def test_fetch_posts_for_subs_partial_failure(monkeypatch) -> None:
    monkeypatch.setattr("rollup.reddit.fetch.time.sleep", lambda _s: None)

    class _FlakyClient:
        def __init__(self) -> None:
            self.calls = 0

        def fetch_listing(
            self,
            sub: str,
            sort: str,
            *,
            time_filter: str | None = None,
            limit: int = 25,
        ) -> tuple[Literal["json", "rss"], str]:
            del sort, time_filter, limit
            self.calls += 1
            if sub == "bad":
                from rollup.reddit.session import RedditSessionError

                raise RedditSessionError(
                    "Reddit JSON r/bad/hot failed (429): content-type=text/html"
                )
            json_path = FIXTURES / "listing_hot.json"
            return "json", json_path.read_text(encoding="utf-8")

    cfg = RedditConfig(enabled=True, sort="hot", limit=10)
    subs = (
        RedditSub(name="python", enabled=True),
        RedditSub(name="bad", enabled=True),
    )
    result, failures = fetch_posts_for_subs(
        subs,
        config=cfg,
        lookback_days=3650,
        client=_FlakyClient(),
    )
    assert len(result["python"]) == 2
    assert "bad" not in result
    assert len(failures) == 1
    assert "r/bad" in failures[0]


def test_fetch_posts_for_subs_does_not_retry_404(monkeypatch) -> None:
    monkeypatch.setattr("rollup.reddit.fetch.time.sleep", lambda _s: None)

    class _NotFoundClient:
        calls = 0

        def fetch_listing(
            self,
            sub: str,
            sort: str,
            *,
            time_filter: str | None = None,
            limit: int = 25,
        ) -> tuple[str, str]:
            del sort, time_filter, limit
            _NotFoundClient.calls += 1
            raise RedditNotFoundError(
                "Reddit JSON r/missing/hot failed (404): content-type=text/html"
            )

    cfg = RedditConfig(enabled=True, sort="hot", limit=10)
    subs = (RedditSub(name="missing", enabled=True),)
    _NotFoundClient.calls = 0
    result, failures = fetch_posts_for_subs(
        subs,
        config=cfg,
        lookback_days=7,
        client=_NotFoundClient(),
    )
    assert result == {}
    assert len(failures) == 1
    assert _NotFoundClient.calls == 1


def test_schema_v15_source_fetch_cache(tmp_path: Path) -> None:
    db = tmp_path / "rollup.db"
    conn = init_db(db)
    assert get_schema_version(conn) == SCHEMA_VERSION == 19
    for table in (
        "reddit_posts",
        "reddit_listing_snapshots",
        "linkedin_posts",
        "linkedin_listing_snapshots",
        "linkedin_article_bodies",
        "reddit_sub_catalog",
    ):
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (table,),
        ).fetchone()
        assert row is not None, table
    conn.close()


def test_reddit_catalog_replace_list_and_count(tmp_path: Path) -> None:
    from rollup.reddit.catalog import catalog_count, list_catalog, replace_catalog
    from rollup.reddit.models import RedditCatalogEntry

    conn = init_db(tmp_path / "rollup.db")
    assert catalog_count(conn) == 0
    assert list_catalog(conn) == ()

    fetched = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)
    first = (
        RedditCatalogEntry(
            name="python",
            title="Python",
            over_18=False,
            fetched_at=fetched,
        ),
        RedditCatalogEntry(
            name="nsfw",
            title=None,
            over_18=True,
            fetched_at=fetched,
        ),
    )
    replace_catalog(conn, first)
    conn.commit()
    assert catalog_count(conn) == 2
    listed = list_catalog(conn)
    assert [e.name for e in listed] == ["nsfw", "python"]
    assert listed[0].over_18 is True
    assert listed[1].title == "Python"
    assert listed[1].fetched_at == fetched

    # Naive timestamps are treated as UTC on read.
    conn.execute(
        """
        INSERT INTO reddit_sub_catalog (name, title, over_18, fetched_at)
        VALUES ('rust', 'Rust', 0, ?)
        """,
        ("2026-04-01T00:00:00",),
    )
    conn.commit()
    rust = [e for e in list_catalog(conn) if e.name == "rust"][0]
    assert rust.fetched_at.tzinfo is not None
    assert rust.fetched_at.utcoffset().total_seconds() == 0

    replace_catalog(conn, ())
    conn.commit()
    assert catalog_count(conn) == 0
    assert list_catalog(conn) == ()
    conn.close()


def test_reddit_catalog_respects_limit(tmp_path: Path) -> None:
    from rollup.reddit.catalog import list_catalog, replace_catalog
    from rollup.reddit.models import RedditCatalogEntry

    conn = init_db(tmp_path / "rollup.db")
    fetched = datetime(2026, 5, 1, tzinfo=timezone.utc)
    entries = tuple(
        RedditCatalogEntry(
            name=f"sub{i:02d}",
            title=f"Sub {i}",
            over_18=False,
            fetched_at=fetched,
        )
        for i in range(5)
    )
    replace_catalog(conn, entries)
    conn.commit()
    limited = list_catalog(conn, limit=2)
    assert [e.name for e in limited] == ["sub00", "sub01"]
    conn.close()
