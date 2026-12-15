# Rollup configuration

Optional TOML config, run profiles, folder themes, and path discovery.
CLI flags always win over files. The web **Configuration Centre** (`/settings`)
edits the same TOML via a shared config service (atomic write, backup, optimistic
concurrency) — there is no separate SQLite “web settings” store for digest config.

## Precedence

1. Built-in defaults (`weekly` profile, `balanced` effort, deterministic folder accents)
2. `~/.config/rollup/config.toml`
3. `./rollup.toml` (current working directory)
4. Selected `--profile` (builtin or `[profiles.*]` from TOML)
5. Explicit CLI flags

Pass `--config PATH` to load a single file instead of the search paths.

The Configuration Centre writes to `--config` when the web process was started with
it; otherwise `./rollup.toml` when that file exists; otherwise
`~/.config/rollup/config.toml` (created on first save).

Inspect the merge:

```bash
rollup config print
rollup --config ./rollup.toml config print --profile daily
```

## Sticky keys ↔ CLI flags

Sticky TOML keys (top-level or under `[profiles.*]`) map to digest CLI flags
through a single registry in `rollup.sticky_flags`. That module drives both:

- applying sticky values onto argparse when the flag was **not** passed on the CLI
  (`apply_sticky_to_namespace`)
- building Run Studio / display argv from an effective sticky view
  (`config_service.build_digest_argv` → `sticky_to_argv`)

When you add a new sticky key that should appear on the CLI, extend
`STICKY_FLAG_SPECS` (and `STICKY_KEYS` in `user_config`) together — coverage is
asserted in tests. The sticky key `profile` is resolved via `--profile` /
`EffectiveConfigView.profile_name`, not the sticky→argv body.

| TOML key | CLI |
|----------|-----|
| `lookback_days` | `--lookback-days` |
| `effort` | `--effort` |
| `grouping_min_size` | `--grouping-min-size` |
| `ollama` | `--ollama` / `--no-ollama` |
| `no_grouping` | `--no-grouping` / `--grouping` |
| `ollama_model`, `llm_model`, `llm_provider`, `summary_profile` | matching `--*` flags |
| `root`, `mail_root`, `output_dir`, `state_dir`, `log_dir` | matching `--*` flags |
| `folder`, `exclude_folder` | `--folder`, `--exclude-folder` |
| `output` | `--output` |
| `profile` | `--profile` (not sticky→argv body) |

`[linkedin]`, `[reddit]`, `[gmail]`, `[scholar]`, `[calibre]`, `[interest]`, `[folders]`, `[profiles.*]`, `[efforts.*]`, and `[ui]` are
separate TOML tables, not sticky keys. `[linkedin].enabled` / `[reddit].enabled` /
`[gmail].enabled` still inject `--linkedin` / `--reddit` / `--gmail` when neither
enable nor disable flag is on the CLI. `[scholar].mode = "detailed"` (or
`--scholar-mode detailed`) is mail enrichment, not a new ingest source.

Scheduler helpers use a **separate** `cron_helpers.build_scheduled_digest_argv` (paths +
`--cron`); do not confuse it with the sticky registry.

## Minimal config

```toml
root = "~/Library/Thunderbird/Profiles/….default/Mail/…/Newsletters.sbd"
mail_root = "~/Library/Thunderbird/Profiles/….default/Mail/…"
output_dir = "~/Documents/rollup-outputs"
lookback_days = 7
effort = "balanced"
```

`output_dir` should live **outside** the mail root (and preferably outside the
git checkout). Default is `~/Documents/rollup-outputs`. Override with
`--output-dir` or sticky `output_dir` in config.toml.

Each digest run keeps only the **current batch** in the output root (dated
Markdown/HTML plus any writer artifacts). Prior batches are moved into
`output_dir/archive/` automatically. `latest.md` / `latest.html` (when
`--latest` is used) and branding assets stay in the root.

## Output writers

By default every discovered writer runs (xteink, txt, json, epub, opds, …). Restrict or
disable via CLI or sticky config:

```toml
output = ["json", "txt"]   # subset
# output = "none"          # Markdown/HTML only
# output = "all"           # explicit default-all

[calibre]
drop_dir = "~/Calibre Library/auto-add"  # optional; skipped when unset
```

`opds` and `calibre` are **destination** writers: optional (failure is partial,
exit 2, not a hard stop). `opds` is also served at loopback `GET /opds` while
`rollup web` runs. `calibre` copies every artifact of the run (EPUB, Atom, HTML,
Markdown, JSON, TXT, XTEINK) into `drop_dir`, which must sit outside the mail
root; `rollup doctor` checks it. See [OUTPUT_WRITERS.md](OUTPUT_WRITERS.md).

![Settings → Outputs: all discovered writers, Markdown/HTML only, or a subset](images/web-settings-outputs.png)

## Folder themes

By default folders get a stable accent color from their name (no emoji).
Override per folder:

```toml
[folders.tech]
emoji = "💻"
accent = "#4a7fd4"
display_name = "Technology"
order = 10

[folders.hoops]
emoji = "🏀"
accent = "#e8923a"
order = 20
```

`display_name` replaces the raw folder name in digests; `order` sorts sections
(lower first), then alphabetical.

## Summaries (sticky)

```toml
ollama = true                  # enable LLM calls (not Ollama-only)
ollama_model = "llama3.2"      # Ollama default/fallback/group model
llm_provider = "ollama"        # ollama | litellm (fallback/group path)
llm_model = "openai/gpt-4o"    # LiteLLM model when llm_provider = litellm
summary_profile = "standard"
effort = "balanced"
```

API keys and `--llm-api-base` are **not** sticky (CLI/env only). Custom summary
profile JSON may set `"provider": "litellm"` per profile; that overrides the
global `llm_provider` for those jobs only.

`--final-review` is independent of `--ollama`: it can run whole-digest QA on a
preview-summary digest. `--group-summaries` still requires `--ollama`.
When the fitted review prompt still exceeds the model context window, review is
**skipped** (`review_source=skipped`, sidecar written) rather than failing the
run: dated digest and `latest.*` may still publish. Apply mode never patches a
skipped review.

Built-in summary profiles (`--list-summary-profiles`) and default type routes:

| Profile | Typical model (`balanced`) | Use |
|---------|----------------------------|-----|
| `rough` | `llama3.2:3b` | Short updates and link roundups |
| `standard` | `qwen2.5:7b` | Default balanced profile |
| `deep` | `gpt-oss:20b` | Analytical or policy-heavy items |
| `max` | `qwen3.6:27b` | Long essays |

| Newsletter type | Profile |
|-----------------|---------|
| `short_update`, `link_roundup` | `rough` |
| `multi_section_digest`, `unclassified` | `standard` |
| `essay` | `max` |
| `item_list` | `preserve` |
| `academic_paper` | `deep` |

Custom profile JSON, `think` / `num_predict`, and routing flags: [EXAMPLES.md](EXAMPLES.md#digest-with-ollama-recommended-full-run).

## Effort model overrides

Built-in `light` / `balanced` / `high` ladders keep the same profile names and
type routes. `--list-efforts` prints the effective bundle. Built-in defaults:

| Effort | Rough | Standard | Deep | Max | Group / fallback | Final review | `max_chars_for_llm` |
|--------|-------|----------|------|-----|------------------|--------------|---------------------|
| `light` | `llama3.2:3b` | `llama3.2:3b` | `qwen2.5:7b` | `qwen2.5:7b` | `llama3.2:3b` | `qwen2.5:7b` | 20_000 |
| `balanced` (default) | `llama3.2:3b` | `qwen2.5:7b` | `gpt-oss:20b` | `qwen3.6:27b` | `llama3.2:3b` | `qwen2.5:7b` | 30_000 |
| `high` | `qwen2.5:7b` | `gpt-oss:20b` | `qwen3.6:27b` | `qwen3.6:27b` | `qwen2.5:7b` | `gpt-oss:20b` | 50_000 |

Override **models** per effort in TOML (or the Configuration Centre):

```toml
[efforts.high]
rough = "qwen2.5:14b"
standard = "gpt-oss:20b"
deep = "qwen3:32b"
max = "qwen3:32b"
ollama_model = "qwen2.5:14b"
final_review_model = "gpt-oss:20b"
```

Omitted keys keep the built-in default. A sticky `ollama_model` or CLI
`--ollama-model` / `--final-review-model` still wins for the group/fallback and
review companions. `--list-efforts` and doctor show the effective models after
overrides. Custom `--summary-profile-set` JSON is unchanged (and still cannot
combine with `--effort`).

### Single-model override (run only)

`--single-model NAME` points every summary profile, group/fallback, and final
review at one model for **this run only** (not sticky). Effort still controls
`max_chars_for_llm`, timeouts, and routing. Useful when you want one Ollama tag
without editing the whole ladder:

```bash
rollup digest --ollama --effort balanced --single-model qwen2.5:7b
rollup doctor --ollama --single-model qwen2.5:7b --network
```

Run Studio exposes the same knob in **Compose**: a checkbox plus, for Ollama, a dropdown of local tags (filled after the page loads via `POST /run/ollama-models`; GET `/run` never contacts Ollama). LiteLLM uses a text field. Checking the box enables LLM summaries for that run. Not saved to TOML.
Explicit `--ollama-model` / `--final-review-model` still win when set.

## UI preferences

Web-only preferences live in the same TOML under `[ui]` (still not SQLite):

```toml
[ui]
landing_page = "home"          # home (default) | archive | run | settings
preferred_view = "html"        # html | markdown | entries
onboarding_complete = false
```

## LinkedIn content searches (optional)

Each saved LinkedIn **content search** URL is ingested like a mailbox folder
(include/exclude, themes, grouping, rendering). Fetch is **opt-in network**
(same idea as `--ollama`): off unless `[linkedin].enabled = true` and/or you
pass `--linkedin`.

TOC layout (`[linkedin].layout`, default **`feed`**) controls section names:

| Layout | Digest section(s) |
|--------|-------------------|
| `feed` (default) | one `linkedin:feed` section |
| `per_source` | one section per author (`linkedin:<member-id>`) |
| `per_search` | one section per named search (`linkedin:<slug>`) |

v1 supports **faceted author lists** (`fromMember=…` on a content-search URL).
Rollup fetches each author’s recent posts via LinkedIn’s Voyager
`profileUpdatesV2` API using **your** logged-in session. Keyword-only content
search, company pages, follows, and mentions are not supported yet (see
[ROADMAP.md](ROADMAP.md)).

```toml
[linkedin]
enabled = true   # opt-in fetch on digest; default false
article_fetch = true   # fetch linked article bodies for link posts (default on)
fetch_ttl_hours = 24   # reuse listing/article cache within this window; 0 = always fetch
layout = "feed"        # feed (default) | per_source | per_search

[linkedin.searches.general]
url = "https://www.linkedin.com/search/results/content/?origin=FACETED_SEARCH&fromMember=%5B%22ACo…%22%5D"
display_name = "General"
enabled = true

[linkedin.searches.bbnj]
url = "https://www.linkedin.com/search/results/content/?origin=FACETED_SEARCH&fromMember=%5B%22ACo…%22%5D"
display_name = "BBNJ"
enabled = true
```

### Session cookies (environment only)

Step-by-step (Chrome / Firefox / Safari): [EXAMPLES.md](EXAMPLES.md#2-copy-session-cookies-li_at-and-jsessionid).

Copy both cookies from a logged-in browser (DevTools → Application/Storage →
Cookies → `https://www.linkedin.com`). **Never** put them in TOML, Settings, or
git.

| Cookie | Environment variable | Role |
|--------|----------------------|------|
| `li_at` | `ROLLUP_LINKEDIN_LI_AT` | Session |
| `JSESSIONID` | `ROLLUP_LINKEDIN_JSESSIONID` | Voyager CSRF (`ajax:…`; surrounding quotes optional) |

They rotate together. If a run returns 401, refresh **both** from the same pane.

**Persistent env file (recommended on your machine):** put the variables in
`~/.config/rollup/env` (mode `600`). Rollup loads this file at startup and does
not override variables already set in the shell. Override the path with
`ROLLUP_ENV_FILE` if needed. Still never commit this file or put secrets in TOML.
Optional Reddit OAuth variables belong in the same file.

```bash
# ~/.config/rollup/env
ROLLUP_LINKEDIN_LI_AT=…
ROLLUP_LINKEDIN_JSESSIONID=ajax:…
```

One-off shell exports still work:

```bash
export ROLLUP_LINKEDIN_LI_AT='…'
export ROLLUP_LINKEDIN_JSESSIONID='ajax:…'
rollup digest --linkedin --folder linkedin:general
```

For launchd/cron, pass the same variables in the job environment (plist
`EnvironmentVariables`, or a wrapper script). Do not write them into
`config.toml`.

### Behaviour

- Enable: `[linkedin].enabled = true` and/or `rollup digest --linkedin`. `--no-linkedin` turns fetch off for that run.
- Listing cache: `fetch_ttl_hours` (default `24`) skips Voyager when the last listing snapshot is still fresh. `0` always fetches (but still persists). `--linkedin-refresh` bypasses the cache for one run. On fetch failure, a stale snapshot is reused when available (`linkedin_cache_stale`).
- Article fetch: `[linkedin].article_fetch = true` by default — link posts also fetch the URL from Voyager `ArticleComponent` (external blogs, Pulse). Adds HTTP beyond Voyager; disable with `[linkedin].article_fetch = false` or `--no-linkedin-article-fetch`. Failures leave the commentary teaser and add a parse warning (`linkedin_article_fetch_failed`, `linkedin_article_empty`, …); they do not fail the digest.
- URL must be `https://www.linkedin.com/search/results/content/…` with a `fromMember` facet (author `ACo…` ids). Copy it from LinkedIn after filtering Content search by people.
- `--folder` / `--exclude-folder` accept the layout’s folder names (`linkedin:feed` by default; `linkedin:<slug>` when `layout = "per_search"`).
- Posts are dated from LinkedIn activity ids; the digest **lookback window** still applies after ingest (older posts are skipped, not listed as undated).
- `linkedin:*` folders stay **standalone** (no `notification_stream` grouping). Subject prefers the article title when present; preview keeps the full body up to 2000 characters.
- Caps (per search): 20 authors, 2 pages × 10 posts each, 100 posts total, 2s backoff between requests. Article fetch: 50 URLs per run, 1s backoff.
- Message identity is `li:activity:…`; author source key is `li:member:…` (mute with `rollup sources disable li:member:…`).
- Fetch failure **partial** (exit 2) when mail still publishes; LinkedIn-only runs **hard-fail** (exit 1) when fetch cannot proceed.
- `--dry-run` and web **GET** routes never contact LinkedIn (dry-run warns if cookies are missing).

Configure named search URLs in the web **LinkedIn** page (`/linkedin`). Settings
only toggles fetch on/off. The LinkedIn page stores URLs and display names only.
How to copy cookies and run: [EXAMPLES.md](EXAMPLES.md#linkedin-content-searches-opt-in-network). Failures: [TROUBLESHOOTING.md](TROUBLESHOOTING.md#linkedin-fetch-failed-401--429--checkpoint).

`[linkedin].layout` is also editable on the LinkedIn page (`/linkedin`). `per_search` is the legacy one-section-per-saved-search mode.

## Reddit subreddits (optional)

> **Suspended 2025-12-15:** Listing ingest is **off in this release** (`REDDIT_INGEST_SUSPENDED` in `src/rollup/reddit/suspend.py`). `[reddit].enabled`, `--reddit`, and `--reddit-refresh` are ignored until [ROADMAP — Reddit ingest resume](ROADMAP.md#reddit-ingest-resume) ships. Sub config and cache remain; digests are mail + other sources only.

Opt-in like LinkedIn: off unless `[reddit].enabled = true` and/or `--reddit` (when ingest is not suspended).

Fetch uses a **transport ladder** (first success wins): optional **OAuth JSON** (when env credentials are set) → **public JSON** → **www RSS** → **old.reddit RSS**. No Reddit account is required. Sorts `rising` and `controversial` map to `hot` on RSS/JSON listing paths. Unauthenticated feeds are often rate-limited (~1 request per minute per sub).

```toml
[reddit]
enabled = true
fetch_ttl_hours = 24   # reuse listing cache within this window; 0 = always fetch
layout = "feed"          # feed | per_source
sort = "hot"             # hot | new | top | rising | controversial
limit = 10
mode = "summary"         # summary | posts
# time_filter = "week"   # optional; for sort=top, otherwise derived from lookback

[reddit.subs.python]
enabled = true

[reddit.subs.machinelearning]
enabled = true
mode = "posts"
limit = 5
# display_name / emoji / accent / order work like [folders.*]
```

### Optional auth (environment only)

Public JSON/RSS is often **403** without auth. Configure **one** of these in `~/.config/rollup/env` (never TOML):

**OAuth app (recommended)** — create a [reddit app](https://www.reddit.com/prefs/apps) (script or web). Client id + secret only → `client_credentials` grant; add username + password for the script-app password grant instead.

```bash
ROLLUP_REDDIT_CLIENT_ID=…
ROLLUP_REDDIT_CLIENT_SECRET=…
# optional for password grant:
ROLLUP_REDDIT_USERNAME=…
ROLLUP_REDDIT_PASSWORD=…
```

**Browser session** — DevTools → Application → Cookies → `reddit_session` for `.reddit.com`:

```bash
ROLLUP_REDDIT_SESSION=…
```

Optional: `ROLLUP_REDDIT_USER_AGENT=web:rollup:1.0 (by /u/yourname)` if Reddit still blocks (default uses `ROLLUP_REDDIT_USERNAME` when set).

### Behaviour

- Enable: `[reddit].enabled = true` and/or `rollup digest --reddit`. `--no-reddit` turns fetch off for that run.
- Listing cache: `fetch_ttl_hours` (default `24`, max `168`) skips the network when the last listing snapshot is still fresh and large enough for the requested cap. `0` always fetches (but still persists). `--reddit-refresh` bypasses the cache for one run. On fetch failure, a stale snapshot is reused when available (`reddit_cache_stale`).
- **Reddit** page (`/reddit`): add subreddit names, checkbox which subs to include, per-sub overrides for mode/sort/cap, layout, and TTL. Selections saved in TOML.
- `layout = feed`: all posts in `reddit:feed`; summary-mode subs become `subreddit_digest` groups, per-post subs stay standalone.
- `layout = per_source`: one folder `reddit:<sub>` per enabled sub.
- Global defaults apply when per-sub keys are omitted.
- `time_filter` applies to `sort = top` (`day` / `week` / `month` / `year`). If omitted, Rollup derives it from `--lookback-days`.
- Caps: 10 posts/sub default (max 50), max 100 enabled subs, **70s backoff** between subs (~1 request/minute). CLI logs and the Reddit / Run Studio pages show the estimated wait (cached subs are not counted). HTTP 429 adds extra wait (retry remaining subs once after a longer backoff).
- Message identity `reddit:t3:<id>`; source key `reddit:sub:<name>` (mute with `rollup sources disable reddit:sub:…`).
- Fetch failure **partial** (exit 2) when mail still publishes; Reddit-only runs **hard-fail** (exit 1).
- `--dry-run` and web **GET** never contact Reddit.

## Gmail

Optional **read-only Gmail API** ingest for people whose newsletters live in Gmail labels rather than a Thunderbird mbox tree. Gmail is a *mail backend*, not a side-source: each message is real RFC 822 mail fed through the same parser as mbox, so identity (`mid:` + Message-ID), `content_hash`, and `source_key` are identical whichever path a newsletter arrives by. If you run Thunderbird **and** Gmail ingest, duplicates collapse automatically.

Labels become digest folders. With `label_prefix = "Newsletters"`, label `Newsletters/tech` becomes folder `tech` (the Gmail equivalent of a `Newsletters.sbd` tree). Folder themes, include/exclude, Quality, and the source registry work unchanged.

```toml
[gmail]
enabled = true
label_prefix = "Newsletters"        # take every label underneath; strip it from folder names
# labels = ["Digests", "Work/Weekly"]  # and/or explicit labels (max 100)
# strip_prefix = "Newsletters"       # defaults to label_prefix
fetch_ttl_hours = 6                  # reuse the label sync within this window (0–168); 0 = always sync
max_messages_per_label = 200         # newest first, per label (1–1000)
# extra_query = "-label:muted"       # appended to the Gmail search used for the window
```

### One-time authorisation

Credentials never live in TOML. Create an OAuth client in Google Cloud (**APIs & Services → Credentials → OAuth client ID → Desktop app**, with the Gmail API enabled), then:

```bash
# ~/.config/rollup/env  (chmod 600; or ROLLUP_ENV_FILE)
ROLLUP_GMAIL_CLIENT_ID=…apps.googleusercontent.com
ROLLUP_GMAIL_CLIENT_SECRET=…

rollup gmail auth              # opens a browser; loopback redirect on 127.0.0.1 (PKCE)
rollup gmail auth --no-browser # print the authorisation URL instead of opening a browser
rollup gmail auth --manual     # SSH / containers: paste the redirect URL instead
rollup gmail labels            # list labels (network); * marks the ones your config selects, with folder names
rollup gmail status            # offline: credentials, token scope, label cache
```

The only scope requested is `gmail.readonly`; the refresh token is written to `{state_dir}/gmail_token.json` (mode 600). A token granted with any other scope is refused — revoke Rollup at `myaccount.google.com/permissions` and re-run `auth` (also the fix when Google returns no refresh token). `rollup doctor` reports a `gmail_auth` check when Gmail is enabled.

### Behaviour

- Enable: `[gmail].enabled = true` and/or `rollup digest --gmail`. `--no-gmail` turns it off for a run.
- Sync per label: `messages.list` for the lookback window (`after:` padded by a day) then `messages.get?format=raw` **only for ids not already cached**. Raw mail is stored zlib-compressed in `rollup.db` (schema **v18**, `gmail_messages` / `gmail_label_sync`); payloads over 2 MB are skipped; raw rows older than 120 days are swept.
- `fetch_ttl_hours` (default `6`) serves a label from cache without any API call; `--gmail-refresh` forces a sync. On failure a stale snapshot is reused (`gmail_cache_stale`), otherwise `gmail_fetch_failed` marks the run **partial** (exit 2). Gmail-only runs with nothing fetched hard-fail (exit 1). Missing credentials or token add `gmail_no_credentials` / `gmail_no_token` warnings instead of calling the network.
- `--folder` / `--exclude-folder` take the mapped folder names (`tech`, not `Newsletters/tech`).
- A Gmail-only setup may have no local mbox root at all; `--root` is tolerated missing when Gmail is enabled and configured.
- Rollup never modifies Gmail: no label changes, no read state, GET-only client.
- `--dry-run` and web **GET** never contact Gmail; dry-run reports which labels would sync or be served from cache.
- Settings page: enable, label prefix, explicit labels, plus an offline credentials/token/cache summary.
- When the TTL has expired and the label snapshot has a `historyId`, the next sync is GET `history.list` plus GET `messages.get` for ids not already cached (at most four in flight). `--gmail-refresh` skips history and lists the window. An expired history id falls back to that full list and warns `gmail_history_expired`. A fresh TTL still makes no network call, including no profile call. Schema for the raw cache remains v18; continuity, RSS, and attempt rows are schema **v19**.

## RSS / Atom feeds (optional)

Opt-in ingest for the collection window. Not an unread inbox.

```toml
[rss]
enabled = false
layout = "feed"          # feed | per_source
fetch_ttl_hours = 24

[rss.feeds.example]
url = "https://example.com/feed.xml"
enabled = true
```

- Enable with `[rss].enabled` or `rollup digest --rss`. `--no-rss` turns it off. `--rss-refresh` bypasses the TTL.
- HTTPS only. Private, loopback, and link-local hosts are rejected, including on redirects. Credentials in the URL are rejected.
- Layout `feed` uses folder `rss:feed`. `per_source` uses `rss:<host>`.
- Caps: 40 feeds, 30 items per feed, 1 MB response, 32 KB stored body. A document that declares a DTD is rejected.
- Items inside the lookback are included. Missing dates stay as undated review items.
- Cache lives in `rollup.db` (`rss_feeds`, `rss_items`). HTTP 304 reuses items. A failed fetch reuses a stale snapshot (`rss_cache_stale`) or marks the run partial (`rss_fetch_failed`). An RSS-only failure with nothing parsed is exit 1.
- Manage feeds at `GET /rss` while `rollup web` is running. GET does not fetch feeds.

![Settings → Gmail card](images/web-settings-gmail.png)

## Webpage articles (optional)

HTTPS article URLs live in SQLite (`webpage_queue`), not TOML. Add URLs from the web **Articles** page (`/articles`) or the Firefox **Add to Rollup** add-on (`POST /articles/capture`). The next digest fetches pending rows once into folder `webpage:queue` and stores the extracted body. Later runs **reuse that cache** (no refetch) and include an article when it was **saved within the lookback window**, the same date rule as mbox messages. `date_parsed` is the save time (`created_at`). Failed fetches are retryable from the GUI. Pass `--no-webpage` to skip. Caps: 50 fetches per run, 1s backoff, 2MB per page. Message identity is `web:url:<sha256(canonical_url)>`; source key is `web:host:<netloc>`.

## Google Scholar alerts (optional detailed mode)

Scholar alert emails already live in Thunderbird. Rollup detects them from
`scholaralerts-noreply@google.com` / List-ID `scholar-alerts.google.com` (or a
`Scholar Alert:` subject). This is **mail enrichment**, not a new ingest
transport — there is no Scholar API and no extra mailbox.

```toml
[scholar]
mode = "default"          # default | detailed
max_papers_per_email = 8
max_fetches_per_run = 40
```

| Mode | Behaviour | Network |
|------|-----------|---------|
| `default` (ship default) | Treat as other mail. Auto-force newsletter type `item_list` unless the source has a type override, so `preserve` keeps every paper line. | None |
| `detailed` | Replace the alert card with one card per paper. Fetch each landing-page abstract (cached in `scholar_paper_bodies`). LLM summarises each paper when `--ollama` is on; otherwise the abstract excerpt is the preview. | HTTPS at digest time |

CLI `--scholar-mode default|detailed` wins over TOML. Settings (`/settings`) has the same controls. Dry-run never fetches.

## Interest profile (attention)

Prose, not weights. Ranking annotates the briefing and **never drops** included
mail. Empty profile uses Quality scores, saved/dismissed interaction, and
source priority only; if those are empty too, every item is `worth_scanning`.

```toml
[interest]
profile = """
I care about local-first tools, LLM evals, and shipping software.
Background: crypto markets, celebrity news.
"""
```

CLI: `--interest-file PATH` replaces the TOML profile for that run.
`--no-attention` skips ranking (inclusion still matches). `--attention-report`
prints band counts. Optional LLM reband runs only with `--ollama` and a
non-empty profile; failures keep the heuristic bands.

Settings → Interest profile has the same textarea. Cutoffs are documented
constants, not TOML knobs. See [design/briefing-arc.md](design/briefing-arc.md).

Cross-source **coverage** clustering is on by default (lexical URL/title overlap).
`--no-coverage` skips it. `--coverage-report` prints clusters. Cards stay in
their folders; the overlay only adds “Covered N ways”.

A **glance** (“this window at a glance”) is always built offline from Start here
titles, coverage themes, and folder counts. `--briefing-synthesis` (requires
`--ollama`) may replace it with an LLM narrative. Final-review stays editorial QA.

Corpus **search** and grounded **Ask** sit outside the digest: `rollup search QUERY`
and `GET /search?q=` are FTS over the reader-body cache (schema v17). `rollup ask`
and `POST /ask` require `--ollama` / sticky `ollama` and may only answer from
those hits. Source **suggestions** (`rollup sources suggest`, Quality/Registry
cards) are live and never auto-applied.

`detailed` unwraps `scholar.google.com/scholar_url?url=…`, rewrites `arxiv.org/pdf/…` to `/abs/…`, and skips raw PDFs (`scholar_pdf_skipped` — email title/authors/snippet only). Fetch failures fall back to the email snippet (`scholar_fetch_failed`) and do not fail the digest. Papers stay in the Thunderbird folder section, standalone, with `message_key` `scholar:paper:<sha256(url)>` and the parent Scholar `source_key`. They are **not** added to the Articles queue.

## Run profiles vs effort

| Lever | Controls |
|-------|----------|
| `--profile` / `[profiles.*]` | Digest habits: lookback, folders, grouping, optional sticky `effort` / `ollama` |
| `--effort` | LLM model ladder only (`light` / `balanced` / `high`) |

Built-in profiles:

| Name | lookback_days | grouping |
|------|---------------|----------|
| `weekly` (default) | 7 | on |
| `daily` | 1 | on |

Custom profiles:

```toml
[profiles.sports]
lookback_days = 3
folder = ["hoops"]
effort = "light"
```

```bash
rollup digest --profile sports
rollup digest --list-profiles
```

## Path discovery

If `root` / `mail_root` are not set in config or CLI:

1. Use `~/email/gmail/Newsletters.sbd` when that directory exists (back-compat).
2. Otherwise scan macOS Thunderbird profiles for a single `Newsletters.sbd`.
3. If zero or multiple candidates are found, set paths explicitly (doctor explains how),
   or run `rollup init`, which walks the same discovery, asks for what it cannot find,
   refuses writable directories inside the mail root, and writes the sticky keys for you.

## Guided setup (`rollup init`)

```bash
rollup init                       # interactive; writes ~/.config/rollup/config.toml (or ./rollup.toml / --config)
rollup init --yes --root ~/Thunderbird/…/Newsletters.sbd --state-dir ~/rollup/state --output-dir ~/rollup/out
rollup init --dry-run             # print the TOML, write nothing
rollup init --gmail-label-prefix Newsletters/   # Gmail-only setup; then `rollup gmail auth`
```

`init` merges into an existing file through the same atomic, backed-up writer as the
web Settings page, so folder themes, profiles, and model overrides survive. It never
probes the network unless you answer yes to the optional Ollama check, and it finishes
with `rollup doctor` unless `--skip-doctor` is given.

A Gmail-only setup (`[gmail]` configured and enabled, no local mbox) may leave
`root` pointing at a directory that does not exist; the run warns and continues.

## Related

- Product contract: [CONTRACT.md](CONTRACT.md)
- Comparison: [COMPARISON.md](COMPARISON.md)
- Roadmap: [ROADMAP.md](ROADMAP.md)
- Web UI (Settings + Run Studio + Articles + LinkedIn + Reddit + Gmail card): [WEB.md](WEB.md)
- Docker (default deploy): [DOCKER.md](DOCKER.md)
- Source policy (per-newsletter overrides): [SOURCES.md](SOURCES.md)
- Examples: [EXAMPLES.md](EXAMPLES.md)
- Troubleshooting (LinkedIn session, Reddit ladder, listing cache): [TROUBLESHOOTING.md](TROUBLESHOOTING.md)
