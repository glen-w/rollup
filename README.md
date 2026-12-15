<p align="center">
  <img src="assets/rollup_logo.png" alt="Rollup logo" width="120">
</p>

# Rollup

Local-first personal briefing engine. Turn the sources you deliberately follow
into a calm, high-quality periodic digest — without surrendering the underlying
data or your choice of inference.

Rollup reads newsletters from your existing Thunderbird mbox store (or
read-only Gmail labels, plus optional LinkedIn, Reddit, and webpage sources),
classifies them, and writes **the rollup** — Markdown, HTML, and optional
EPUB / e-ink / OPDS artifacts — without modifying any mail.

![The rollup: a bounded HTML briefing with a glance, contents, and per-folder sections](docs/images/briefing-html.png)

Thunderbird owns the ongoing stream. Rollup takes a time window and produces a
**bounded reading object**. It is not an RSS reader: there is no unread count,
no scrolling feed, and no “mark all read.” Optional network sources are ingest
transports for that window, the same way LinkedIn and Reddit already are.

You do not need a special newsletter address, a second mailbox, or to make
Rollup authoritative for subscriptions.

## Quick start (Docker)

Recommended deploy: Docker Compose. Web UI + digest share host config, state, output, and mail mounts.

```bash
mkdir -p ~/.config/rollup ~/Documents/rollup-outputs ./state ./logs
touch ~/.config/rollup/config.toml ~/.config/rollup/env
chmod 600 ~/.config/rollup/env

cp docker-compose.override.yml.example docker-compose.override.yml
# edit override paths if your mail/config/output dirs differ
docker compose up -d --build
open http://localhost:8765
```

Configure paths and run digests from the UI (Settings / Run Studio). Details: [docs/DOCKER.md](docs/DOCKER.md).

![Run Studio: compose a run, check the effective configuration, run the digest, open the artifacts](docs/images/run-studio-workflow.gif)

The stranger proof does not use `docker-compose.override.yml` and does not need Ollama. **Preview** is the default digest mode (`rollup digest` with no `--ollama`); it is not a dry-run. Thunderbird mbox is the primary input; an optional read-only Gmail API backend (`[gmail]`, `rollup gmail auth`) feeds the same parser.

```bash
docker compose -f docker-compose.ci.yml build
./scripts/ci-compose-preview.sh
```

That script is the Compose stranger proof: fixture `tests/fixtures/Newsletters.sbd` → preview digest containing `Quick thoughts on learning`, exit 0, artifact ≤256KB. An empty lookback window prints `empty_window:` and exits 0. An unreadable store prints `store_unreadable:` and exits non-zero. GitHub Actions CI is a smoke (install, version, fixture doctor, offline preview digest) until `make check` stays green — then this job returns ([docs/ROADMAP.md](docs/ROADMAP.md)).

Host Python / venv install is an advanced alternative — see [Install](#install) below. Sticky settings: `~/.config/rollup/config.toml` or `./rollup.toml` — [docs/CONFIG.md](docs/CONFIG.md).

## Documentation

| Doc | Purpose |
|-----|---------|
| [docs/DOCKER.md](docs/DOCKER.md) | Default deploy (Compose; host config/state/output mounts) |
| [docs/EXAMPLES.md](docs/EXAMPLES.md) | Runnable commands (inventory, digest, web, cron, LinkedIn, Reddit, Gmail, Scholar, OPDS / Calibre) |
| [docs/CONFIG.md](docs/CONFIG.md) | TOML sticky config, profiles, paths, LinkedIn / Reddit / Gmail / webpage / Scholar, effort ladders |
| [docs/WEB.md](docs/WEB.md) | Local web UI (Archive, Settings, Run Studio, Articles, LinkedIn, Reddit, Admin) |
| [extension/firefox/README.md](extension/firefox/README.md) | Firefox Add to Rollup (temporary add-on) |
| [docs/CONTRACT.md](docs/CONTRACT.md) | Product contract and publication integrity |
| [docs/COMPARISON.md](docs/COMPARISON.md) | Where Rollup sits relative to other readers and AI digests |
| [docs/ROADMAP.md](docs/ROADMAP.md) | 1.0 bar, the edition arc after it, parked transports, non-goals |
| [docs/CRON.md](docs/CRON.md) | launchd / crontab scheduling |
| [docs/SOURCES.md](docs/SOURCES.md) | Source registry and muting |
| [docs/OUTPUT_WRITERS.md](docs/OUTPUT_WRITERS.md) | `--output` writers (txt, json, epub, xteink, opds, calibre) |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Doctor, LinkedIn session, exit codes |
| [docs/design/firefox-capture.md](docs/design/firefox-capture.md) | Firefox capture: packages, SLOC, reload, known issues, review checklist |
| [docs/design/briefing-arc.md](docs/design/briefing-arc.md) | Briefing-layer invariants (attention, coverage, synthesis, FTS) |
| [CHANGELOG.md](CHANGELOG.md) | Release notes |

Quick picks: [DOCKER](docs/DOCKER.md) · [EXAMPLES](docs/EXAMPLES.md) · [CONFIG](docs/CONFIG.md) · [WEB](docs/WEB.md)

Hosted site (GitHub Pages): landing in [`website/`](website/) plus Sphinx HTML from this `docs/` tree at `/guide/`. Preview locally with `pip install -e '.[docs]' && make pages-site`, then open `_site/index.html`.

## Safety guarantee

Rollup is **strictly read-only** with respect to your Thunderbird mail store. It never modifies, deletes, renames, or writes anything under your mail root (default: `Path.home() / "email" / "gmail"`).

All output, state, and logs are written outside the mail store.

> Avoid running while Thunderbird is compacting or actively syncing large folders. The script is read-only, but mbox may be temporarily inconsistent.

## Requirements

- **Docker Desktop** (or Docker Engine + Compose v2) for the default deploy
- Thunderbird mbox format (not Maildir) — or Gmail labels via the optional read-only Gmail API ingest
- **No Ollama server required** for the default digest workflow
- Python 3.10+ only if you use the host/venv install below

## Install

### Default: Docker

See [Quick start](#quick-start-docker) and [docs/DOCKER.md](docs/DOCKER.md).

### Advanced: host Python / venv

For local development, packaging extras, or running the CLI without Compose:

| Method | Command |
|--------|---------|
| PyPI (when published) | `pip install rollup` |
| Git checkout | `pip install .` |
| Editable dev checkout | `pip install -e ".[dev]"` |
| Web UI (Flask) | `pip install 'rollup[web]'` or `pip install -e '.[web]'` |
| LiteLLM providers | `pip install 'rollup[llm]'` |
| EPUB writer | `pip install 'rollup[epub]'` |
| Dev + web + tests | `pip install -e ".[dev,web]"` |
| Hosted docs (Sphinx) | `pip install -e '.[docs]'` then `make docs` / `make pages-site` |
| uv (from checkout) | `uv sync --extra dev --extra web` |

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,web]"
rollup init        # guided setup: finds Thunderbird, writes ~/.config/rollup/config.toml, runs doctor
rollup digest
rollup web --open
```

`rollup init` is the answer when discovery cannot find your mail: it asks for the
`Newsletters.sbd` path (or a Gmail label prefix), proposes state / output / log
directories outside the mail root, and merges the result into an existing config
without clobbering other keys. `rollup init --yes` takes every default for scripts
and `--dry-run` prints the TOML it would write.

Do not run native `rollup web` and Docker web at the same time (shared `state/rollup.db`).

The default `rollup digest` uses preview excerpts only and makes **no network
calls** unless you opt in with `--linkedin`, `--reddit`, `--gmail`, webpage queue
fetches, `--scholar-mode detailed`, or `--ollama`.

## Network policy

**Default digest performs no network calls.** LLM summarisation is off unless you pass `--ollama` (enablement flag; not Ollama-only).

| Source | Enable | Credentials |
|--------|--------|-------------|
| LinkedIn `fromMember` | `--linkedin` or `[linkedin].enabled` | `ROLLUP_LINKEDIN_*` in `~/.config/rollup/env` (never TOML) |
| Reddit listings | **Suspended** — flags ignored; see [ROADMAP](docs/ROADMAP.md#reddit-ingest-resume) | OAuth resume: `ROLLUP_REDDIT_*` in `~/.config/rollup/env` |
| Gmail labels (read-only API) | `--gmail` or `[gmail].enabled` | `ROLLUP_GMAIL_CLIENT_ID/SECRET` in the env file + one-time `rollup gmail auth` (`gmail.readonly` scope; token in `state_dir`) |
| Webpage articles | default on; `--no-webpage` to skip | None (HTTPS fetch at digest time) |
| Google Scholar alerts | `--scholar-mode detailed` or `[scholar].mode = "detailed"` | None (HTTPS fetch of paper pages; mail already in Thunderbird) |

`--no-ollama` and `--dry-run` suppress message summaries, group summaries, and availability probes. `--dry-run` also skips final review. `--final-review` is not gated on `--ollama`. Summary-related flags are ignored on default runs; Rollup prints a warning if you pass them without `--ollama`.

`--final-review` is independent of `--ollama`: it can QA a preview-summary digest. See [docs/EXAMPLES.md](docs/EXAMPLES.md#final-review-editorial-qa).

## Commands

| Command | Purpose |
|---------|---------|
| `init` | Guided first-run setup: discover mail paths, write sticky TOML, run doctor (`--yes`, `--dry-run`) |
| `inventory` | Discover folders and counts |
| `digest` | Generate the weekly Markdown + HTML digest |
| `doctor` | Setup, safety, and environment diagnostics |
| `cron` | Print launchd/crontab snippets; show last-run status |
| `config` | Print effective merged TOML + profile + defaults (`config print`) |
| `sources` | Manage persistent newsletter source registry (`suggest` for live intelligence) |
| `bodies` | Reader-body cache stats, check, backfill, prune |
| `search` | Full-text search over cached reader bodies, titles, and summaries |
| `ask` | Grounded question over search hits (requires `--ollama`) |
| `gmail` | Read-only Gmail ingest: `auth` (one-time OAuth), `labels`, `status` |
| `web` | Local loopback UI (Archive, Search, Settings, Run Studio, Articles, LinkedIn, Reddit, Admin) |

Runnable recipes: [docs/EXAMPLES.md](docs/EXAMPLES.md). Flag and TOML reference: [docs/CONFIG.md](docs/CONFIG.md). `rollup digest --help` is the complete flag list.

## Output writers

Default MD/HTML stay in core. Niche formats attach as **output writers** after
the digest report is built. **By default every discovered writer runs**; pass
`--output NAME` to select a subset, or `--output none` for Markdown/HTML only.

Built-in writers: **`xteink`**, **`txt`**, **`json`**, **`epub`**, plus the
optional destinations **`opds`** (also served at `GET /opds`) and **`calibre`**
(drop folder; needs `[calibre].drop_dir`) — see
[docs/OUTPUT_WRITERS.md](docs/OUTPUT_WRITERS.md).

## Modes

| Mode | Flags | Meaning |
|------|-------|---------|
| Manual | (default) | Writes dated Markdown + HTML; publishes `latest.*` only with `--latest` |
| Cron / unattended | `--cron` | Quieter, non-interactive run; publishes `latest.*` on success by default |
| Dry-run | `--dry-run` | Parse and report only; no output files, state, logs, or network |
| Preview-summary | default / `--no-ollama` | Uses short body excerpts for entries; not a dry-run |
| Ollama summaries | `--ollama` | Uses local Ollama (or LiteLLM) for entry summaries and type routing |
| Final-review-only | `--final-review` without `--ollama` | Whole-digest QA while entries remain preview summaries |
| Report | `--final-review-mode report` | Writes the final-review JSON sidecar; digest content unchanged |
| Apply | `--final-review-mode apply` | Applies validated summary-only fixes; cron requires `--final-review-allow-cron-apply` |

| Tier | Flags | What you get |
|------|-------|--------------|
| Basic | (default) | Preview summaries — fast, private, no AI server |
| Local AI | `--ollama` | Local Ollama summaries with type-routed profiles |
| QA | `--final-review` | Whole-digest editorial report; works with preview or Ollama summaries |

## Recommended personal setup

1. Bring up with Docker Compose ([docs/DOCKER.md](docs/DOCKER.md)) and confirm `docker compose exec rollup rollup doctor …` is clean.
2. Run a manual weekly non-AI digest from Run Studio (preview summaries, no network).
3. Optionally enable Ollama (point at `host.docker.internal` from the container).
4. Schedule digests — host **launchd**/crontab calling `docker compose exec`, or a native venv install; see [docs/CRON.md](docs/CRON.md).

Live-mail checklist and Ollama routing examples: [docs/EXAMPLES.md](docs/EXAMPLES.md).

## Architecture

Rollup is a local ingest → classify → digest pipeline. Mail is read-only. Optional network sources and LLM calls are opt-in. The web UI is a loopback Flask extra on the same TOML and SQLite.

```
CLI (rollup / python -m rollup)
  cli_parser + sticky_flags + user_config (TOML)
       │
       ├─ digest → pipeline.run_digest
       │     mbox discovery  +  gmail/  +  linkedin/  +  reddit/  +  rss/  +  webpage/  +  scholar/
       │     parse → classify → filter / grouping
       │     summarize (preview excerpts, or --ollama / LiteLLM)
       │     render MD/HTML → output writers → publication
       │     state/rollup.db (schema v19) + manifests + web index
       │
       └─ web → rollup.web (Flask; [web] extra)
             Home · Archive · Search · Sources (Quality | Registry)
             Articles · LinkedIn · Reddit · RSS · Run Studio · Settings · Admin
```

CLI flags always win over TOML. Settings and Run Studio use the same sticky registry (`config_service` / `sticky_flags`). Network listings persist in SQLite and reuse within `fetch_ttl_hours`.

Every non-dry-run digest writes a privacy-safe JSON manifest under `state/manifests/` (including `degradations` and `lifecycle_events`). Exit codes are `0` for success, `1` for hard failure, and `2` for a usable digest with material degradation; exit 2 also prints a one-line `partial: …` summary on stderr — see [docs/CRON.md](docs/CRON.md#exit-codes).

## Project layout

```
src/rollup/                       # package source
src/rollup/cli.py                 # command handlers; re-exports build_parser
src/rollup/init_cmd.py            # `rollup init` guided first-run setup
src/rollup/render/                # digest rendering (model decides, markdown/html emit, files write)
src/rollup/pipeline/              # digest orchestration (`run_digest` plus types/status/ingest/stages/publish)
src/rollup/state/                 # SQLite schema, migrations, and caches (`init_db` public API)
src/rollup/gmail/                 # optional read-only Gmail API ingest (auth, session, cache)
src/rollup/addons/                # destination writers (opds, calibre, kindle)
src/rollup/web/                   # optional Flask UI ([web] extra)
extension/firefox/                # Add to Rollup temporary add-on
tests/fixtures/Newsletters.sbd/   # committed synthetic test data
tests/fixtures/golden/            # byte-exact MD/HTML renders of the fixture digest
docs/                             # CONFIG, WEB, CONTRACT, COMPARISON, ROADMAP, images/, …
website/                          # public landing; Sphinx guide assembled beside it
CHANGELOG.md                      # release notes
```

## Tests

```bash
make check          # ruff + mypy + pytest with the coverage gate (local)
python -m pytest tests/ -q
```

CI is a smoke: install, `rollup --version`, fixture `doctor`, offline preview
digest. Restore the full `make check` matrix and Compose preview once that
suite stays green — [docs/ROADMAP.md](docs/ROADMAP.md).
Rendered output is pinned by goldens under `tests/fixtures/golden/`; regenerate
deliberately with `ROLLUP_UPDATE_GOLDENS=1 python -m pytest tests/test_render_golden.py`
and review the diff.

Regenerate synthetic fixtures: `python tests/generate_fixtures.py`.
