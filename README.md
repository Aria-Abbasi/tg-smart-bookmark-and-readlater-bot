# tg-smart-bookmark-and-readlater-bot

A Telegram read-later service that archives the **readable article**, not just the URL.
Share a link with the bot and it downloads the page, strips navigation and advertising,
stores a local snapshot, estimates reading time, applies deterministic topic tags, and
indexes everything with SQLite FTS5. The same service exposes a private, distraction-free
web reader and a small JSON API for a personal library.

Links expire as URLs; articles disappear behind paywalls or site redesigns. A saved link
is not a saved article. This bot keeps a clean copy in one SQLite database, so search and
reading still work when the original page is gone. Snapshots are user-scoped: the same URL
saved by two people produces two independent rows.

## What it does

- Validates and canonicalizes shared links, removes tracking parameters and fragments,
  and deduplicates per user.
- Fetches HTML with a timeout, redirect limit, byte cap, content-type allowlist, and an
  SSRF guard that rejects credentials, loopback, private, link-local, multicast, and
  non-public DNS results.
- Extracts the main article with trafilatura and falls back to a BeautifulSoup
  article/main selection when trafilatura cannot find enough text.
- Sanitizes the snapshot against a small HTML allowlist and converts it to Markdown for
  search and storage. Scripts, styles, event handlers, `javascript:` links, forms, and
  iframes never reach the database.
- Computes word count and reading minutes (`ceil(words / 220)`) and chooses up to three
  deterministic topic tags from title, headings, domain, and keyword scores.
- Stores title, author, site, publication date, excerpt, snapshot, tags, read state, and a
  content hash in SQLite WAL mode with foreign keys and transactional writes.
- Searches title, author, site, tags, excerpt, and stored Markdown with FTS5 BM25 ranking
  and highlighted snippets.
- Serves signed, expiring reader links from an embedded FastAPI app with in-article find,
  tag editing, print styles, and persisted highlights with character offsets. A
  token-protected JSON API exposes the same library for operator tooling.
- Sends a weekly Sunday digest of three unread articles using a spaced-repetition score:
  older saves and shorter reads come first, and recently digested articles are skipped.
- Resurfaces failed archivals instead of inventing content: the URL is kept, the failure is
  explained, and a Retry action re-runs the pipeline.

## Architecture

```mermaid
flowchart LR
    U[Telegram user] -->|commands, links, callbacks| TG[Telegram Bot API]
    TG -->|long polling| D[aiogram Dispatcher]
    D --> M[Access middleware]
    M --> R[Routers and FSM flows]
    R --> AR[Archive service]
    AR --> F[Fetcher: timeout, size cap, SSRF guard]
    F --> X[Extractor: trafilatura then BeautifulSoup]
    X --> S[Sanitizer: HTML allowlist and Markdown]
    S --> T[Deterministic tagger]
    T --> DB[(SQLite WAL: bookmarks, tags, FTS5, digests, highlights)]
    R --> DB
    W[FastAPI reader and JSON API] --> DB
    W -->|signed HMAC links| U
    SCH[APScheduler] --> DB
    SCH -->|weekly digest cards| TG
    SCH -->|stale snapshot refresh| AR
```

## Repository layout

```text
config.py                     Environment settings and validation
logging_setup.py              Structured JSON logging with redaction
time_utils.py                 UTC parsing, formatting, week boundaries
main.py                       Process entrypoint: polling, reader, scheduler, shutdown
archiver/
  fetch.py                    httpx fetching and the SSRF guard
  extractor.py                Metadata and article extraction
  sanitizer.py                HTML allowlist and HTML-to-Markdown rendering
  tagger.py                   Keyword topic scoring and hashtag parsing
  urls.py                     URL validation, canonicalization, chat extraction
  service.py                  Deduplicate, fetch, extract, persist, refresh
bot/
  factory.py                  Bot, Dispatcher, router wiring, command list, error handler
  middlewares.py              Allowlist authentication and service injection
  keyboards.py                Inline keyboards
  callbacks.py                Compact CallbackData factories
  states.py                   FSM states
  texts.py                    HTML-safe cards, tables, and length handling
  digest.py                   Weekly and on-demand digest delivery
  handlers/                   Commands, sharing, search, tags, bookmarks, digest, fallback
db/
  schema.sql                  Tables, indexes, FTS5 external-content triggers
  database.py                 aiosqlite connection, WAL, pragmas, transactions
  bookmark_store.py           Bookmarks, tags, FTS search, digests, highlights
  user_store.py               Telegram user synchronization
  models.py                   Domain dataclasses and row mapping
web/
  app.py                      FastAPI reader page and JSON API
  reader.py                   Reader context and output sanitization
  security.py                 Signed reader links and constant-time comparison
  schemas.py                  Pydantic request/response models
  templates/                  Jinja2 reader, landing, and error pages
  static/                     CSS and local reader JavaScript
scheduler/jobs.py             Cron jobs for digest and stale snapshot refresh
tests/                        Offline pytest suite
```

## Bot commands

Every command below is registered through `set_my_commands` and handled by a router.

| Command | What happens | Data touched |
| --- | --- | --- |
| `/start` | Welcome message and quick action buttons | user row upsert |
| `/help` | Full command and hashtag reference | none |
| `/library [unread\|all]` | Paginated library, newest first; defaults to unread | bookmarks |
| `/unread` | Shortcut for the unread shelf | bookmarks |
| `/search <query>` | FTS5 search; without a query the bot asks for one | bookmarks, FTS |
| `/tags` | Tag list with counts and filter buttons | tags |
| `/tag <name>` | Library filtered by one normalized tag | tags, bookmarks |
| `/digest` | Sends the digest now without consuming the weekly slot | bookmarks |
| `/random` | Opens a random unread article | bookmarks |
| `/stats` | Totals for saved, unread, read, failed, words, minutes, tags | bookmarks, tags |
| `/cancel` | Clears the active FSM input | FSM state |

Sending a bare hashtag such as `#python` filters the library by that tag. Sending a URL
with hashtags attaches those tags to the new snapshot. Personal browsing commands require a
private chat; link sharing and its confirmation card work in groups too.

## Inline buttons and callback data

Callback payloads stay below Telegram's 64-byte limit. Every button below is registered.

| Callback data | Button | Effect |
| --- | --- | --- |
| `b:open:<id>:<page>:<scope>:<tag>` | Bookmark title or Back | Render the bookmark card |
| `b:mark_read:<id>:<page>:<scope>:<tag>` | Mark read | Set `read_at` |
| `b:mark_unread:<id>:<page>:<scope>:<tag>` | Mark unread | Clear `read_at` |
| `b:archive:<id>:<page>:<scope>:<tag>` | Archive / Retry archive | Re-fetch the snapshot, keeping a good copy on failure |
| `b:retag:<id>:<page>:<scope>:<tag>` | Retag | Open the tag toggle keyboard |
| `b:delete:<id>:<page>:<scope>:<tag>` | Delete | Ask for confirmation |
| `b:confirm_delete:<id>:<page>:<scope>:<tag>` | Delete permanently | Remove bookmark, tags links, and highlights |
| `l:<scope>:<page>` | Unread, All saved, Read, Next, Previous, Refresh page | Paginated library view |
| `s:<page>` | Next, Previous, Refresh | Paginated search results |
| `t:list:0::0` | Tags | Tag overview |
| `t:filter:0:<tag>:<page>` / `t:page:0:<tag>:<page>` | Tag buttons, Previous, Next | Tag-filtered library |
| `t:manage:<bookmark_id>::<page>` | Tags | Open per-bookmark tag management |
| `t:toggle:<bookmark_id>:<tag>:<page>` | Remove #tag | Remove one tag immediately |
| `t:add:<bookmark_id>::<page>` | Add tag | Start the tag-name input |
| `t:done:<bookmark_id>::<page>` | Done | Return to the bookmark card |
| `d:mark_read:<id>` | Mark read on a digest card | Set `read_at` |
| `n:random` / `n:search` / `n:help` / `n:cancel` | Quick actions | Random article, new search input, help, or cancel |

Tag callbacks use the field order `t:<action>:<bookmark_id>:<tag>:<page>`; empty fields
are represented by zero or an empty string, as packed by aiogram `CallbackData`.

## FSM flow

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Archiving: link shared
    Archiving --> Card: snapshot stored
    Archiving --> Failed: fetch or extraction error
    Failed --> Archiving: Retry archive
    Failed --> Idle: /cancel
    Card --> Retag: Retag or Add tag
    Retag --> Card: tag saved
    Retag --> Idle: /cancel
    Card --> Library: Back to library
    Library --> SearchInput: /search without a query
    SearchInput --> SearchResults: query text
    SearchInput --> Idle: /cancel
    Library --> TagInput: /tag without a name
    TagInput --> TagFiltered: tag text
    TagInput --> Idle: /cancel
    Library --> Library: Previous, Next, Read filter
    SearchResults --> SearchResults: Previous or Next
```

## Persistence and search

SQLite opens with WAL journaling, `foreign_keys=ON`, a 5-second busy timeout, a row
factory, and `synchronous=NORMAL`. Schema creation is idempotent and tracked with
`PRAGMA user_version`. Writes use `BEGIN IMMEDIATE` and roll back on failure.

| Table | Purpose |
| --- | --- |
| `users` | Telegram id, username, first name, creation time, digest opt-out |
| `bookmarks` | URL, canonical URL, metadata, snapshot, tags JSON, reading time, status, content hash |
| `tags` | Per-user tag names and normalized slugs |
| `bookmark_tags` | Many-to-many links between bookmarks and tags |
| `digests` | One row per user and local week, with the delivered bookmark ids |
| `highlights` | Quote, character offsets, optional note, creation time |
| `bookmarks_fts` | FTS5 external-content index over title, author, site, tags, excerpt, Markdown |

Insert, update, and delete triggers keep the FTS index synchronized. A refresh therefore
replaces the searchable text without creating duplicate rows. The repository builds safe
FTS queries from at most eight alphanumeric tokens, drops boolean stopwords, quotes each
token, applies prefix matching, and filters by `user_id` in SQL. BM25 ranks results and
`snippet()` returns `<b>` markers; the bot escapes every non-marker character before
sending HTML to Telegram.

A snapshot is capped by the fetch byte limit (3 MB by default) and the stored Markdown
length (`SNAPSHOT_MAX_CHARS`, 400,000 by default). A re-share of a snapshot older than
seven days refreshes it in place; a recent duplicate returns the existing bookmark without
a second fetch.

## Web reader and API

The reader starts on `WEB_PORT` (8080 by default) and is embedded in the same process.
It uses Jinja2 templates, local CSS and JavaScript only, responsive typography, a printed
reading view, a scroll progress indicator, in-article find, back navigation, tag controls,
and persisted highlights.

| Route | Authentication | Purpose |
| --- | --- | --- |
| `GET /healthz` | none | Liveness and database check |
| `GET /` | none | Public landing page, no private data |
| `GET /b/<signed-token>` | HMAC token, 7-day default expiry | Reader page |
| `GET /b/<bookmark-id>?token=<dashboard-token>` | dashboard token | Operator fallback reader |
| `GET /api/bookmarks` | dashboard token | List or search; `q`, `scope`, `limit`, `offset`, `user_id` |
| `GET /api/bookmarks/<id>` | dashboard token | Detail with Markdown, sanitized HTML, highlights |
| `POST /api/bookmarks/<id>/read` | dashboard token | Set or clear read state |
| `POST /api/bookmarks/<id>/tags` | dashboard or reader token | Replace tags, or add/remove by name |
| `GET /api/bookmarks/<id>/highlights` | dashboard or reader token | List highlights |
| `POST /api/bookmarks/<id>/highlight` | dashboard or reader token | Persist a quote and offsets |
| `GET /api/tags` | dashboard token | Tag counts |

The signed link payload contains a version, bookmark id, user id, and Unix expiry, signed
with HMAC-SHA256 truncated to 18 bytes. Verification uses `hmac.compare_digest` and
rejects tampering, unsupported versions, and expired links. Numeric-id fallback requires a
valid dashboard token and returns 404 without one, so bookmark ids cannot be enumerated.
Responses include a strict content security policy, frame denial, no-referrer, nosniff,
permissions policy, HSTS, and `no-store`. Stored HTML is sanitized again on output.

Reader highlights are validated server-side: a non-empty quote, non-negative start,
end greater than start, a span of at most 5,000 characters, and a note of at most 500
characters. The browser sends the signed reader token or dashboard token in a request
header; cross-bookmark tokens receive 403.

## Digest algorithm

The scheduler uses the configured timezone and a cron trigger for `DIGEST_DAY` at
`DIGEST_HOUR:DIGEST_MINUTE`, plus a daily 03:30 stale-snapshot refresh. At most once per
local calendar week (Monday to Sunday), each digest-enabled user with an unread backlog gets
an introduction and up to three article cards with Read online and Mark read buttons.

Selection excludes read, failed, and recently digested articles (14-day cooldown), then
orders by:

```text
age_days + 30 * (220 - min(reading_minutes, 220)) / 220
```

in descending order, with the oldest save as the tie-breaker. Older and shorter articles
therefore surface first. The week is recorded in `digests` only after at least one card is
sent, and only successfully delivered bookmark ids are marked digested. The unique
`(user_id, week_start)` constraint makes a repeated weekly run skip that user. A manual
`/digest` does not consume the weekly slot.

## Security model

- **Access control.** When `ALLOWED_USER_IDS` is set, middleware checks every message and
  callback before a router runs and replies with a generic denial. Data queries are scoped
  by the authenticated Telegram user id; callback handlers re-check ownership instead of
  trusting ids in callback data.
- **SSRF and fetching.** Only http and https are accepted. Credentials, fragments, and
  non-public addresses are rejected. Hostnames are resolved and every address is checked
  for global reachability; redirects are followed manually and re-checked at each hop.
  Requests enforce timeouts, a 3 MB cap, an HTML content-type allowlist, and a bounded
  concurrency semaphore.
- **Untrusted content.** The sanitizer uses an allowlist of structural tags and attributes,
  removes dangerous elements entirely, drops event handlers and script URLs, and rewrites
  relative links and images against the final article URL. Markdown is built from the
  cleaned DOM.
- **SQL.** Every query is parameterized. FTS input is tokenized and quoted; user input is
  never interpolated as SQL identifiers or operators.
- **Tokens.** Reader links are HMAC-signed and expiring, with constant-time comparison.
  Dashboard-token comparisons hash both sides before `compare_digest`. Secrets are never
  logged; structured log fields are redacted for bot-token patterns and key/value secrets.
- **Headers and files.** The reader sends a strict CSP, frame denial, no-referrer, nosniff,
  HSTS, and a permissions policy. The container runs as a non-root user with a persistent
  data volume and a health check.

## Quickstart

Prerequisites: Python 3.11 or 3.12, a Telegram bot token from @BotFather, and (for Docker)
Docker with the Compose plugin.

```bash
git clone https://github.com/Aria-Abbasi/tg-smart-bookmark-and-readlater-bot.git
cd tg-smart-bookmark-and-readlater-bot
cp .env.example .env
# Edit .env: BOT_TOKEN, ALLOWED_USER_IDS, SIGNING_SECRET, DASHBOARD_TOKEN, WEB_BASE_URL
make install
make test
make lint
make check
make run
```

`make install` creates `.venv` and installs the project with development dependencies.
`make test` runs pytest, `make lint` runs Ruff, `make check` validates configuration, and
`make run` starts polling, the reader, and the scheduler. If `.venv` is absent, the
Makefile falls back to `python3` so `make test` and `make lint` can use an existing
environment. Point `PYTHON` at an interpreter that has the development dependencies if the
system interpreter does not. The entrypoint loads `.env` from the working directory;
real environment variables take precedence over file values.

Generate strong values:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Use that output for `SIGNING_SECRET` and a separate value for `DASHBOARD_TOKEN`. Set
`WEB_BASE_URL` to the public HTTPS origin of the reader before sharing cards, because the
bot puts that origin into signed Read online buttons.

### Docker Compose

```bash
cp .env.example .env
# Edit .env and set WEB_HOST=0.0.0.0, WEB_BASE_URL=https://reader.example.com
docker compose up -d --build
docker compose ps
curl -fsS http://localhost:8080/healthz
docker compose logs -f bot
```

The `bookmark-data` volume holds `/data/bookmarks.db` and its WAL files. The service
health check queries `/healthz` every 30 seconds. Do not run more than one writer replica
against the same SQLite file.

## Configuration

All settings are environment variables, validated at startup. `.env.example` contains the
same keys with safe example values.

| Variable | Default | Description |
| --- | --- | --- |
| `BOT_TOKEN` | empty | BotFather token. Required to start the bot. |
| `ALLOWED_USER_IDS` | empty | Comma-separated Telegram user ids. Empty allows everyone. |
| `DATABASE_PATH` | `./data/bookmarks.db` | SQLite file; parent directories are created. |
| `WEB_HOST` | `0.0.0.0` | Reader bind address. |
| `WEB_PORT` | `8080` | Reader and API port. |
| `WEB_BASE_URL` | `http://localhost:8080` | Public origin used in signed reader links. |
| `SIGNING_SECRET` | empty | HMAC key, at least 16 characters. Derived from the bot token if omitted. |
| `SIGNED_URL_TTL_SECONDS` | `604800` | Reader link lifetime, from 60 seconds to one year. |
| `DASHBOARD_TOKEN` | empty | Bearer token for JSON API and numeric reader fallback. Empty disables the API. |
| `DIGEST_DAY` | `sunday` | Cron weekday, 0-6 (Monday=0) or an English day name. |
| `DIGEST_HOUR` | `9` | Digest hour in `DIGEST_TIMEZONE`. |
| `DIGEST_MINUTE` | `0` | Digest minute. |
| `DIGEST_TIMEZONE` | `UTC` | IANA timezone used for the weekly schedule and week key. |
| `DIGEST_ARTICLES` | `3` | Number of articles per digest, 1-10. |
| `FETCH_TIMEOUT_SECONDS` | `15` | Per-request HTTP timeout, 1-120 seconds. |
| `FETCH_MAX_BYTES` | `3145728` | Maximum page size, from 64 KB to 10 MB. |
| `FETCH_MAX_REDIRECTS` | `5` | Redirect hops, 0-10. Each hop is SSRF-checked. |
| `FETCH_CONCURRENCY` | `4` | Maximum simultaneous fetches, 1-16. |
| `USER_AGENT` | TelegramReadLaterBot/1.0 (+repository URL) | User agent sent to article sites. |
| `SNAPSHOT_MAX_CHARS` | `400000` | Maximum stored Markdown characters per snapshot, 10,000-2,000,000. |
| `REFRESH_MAX_AGE_DAYS` | `7` | Re-sharing an older snapshot refreshes it. |
| `STALE_REFRESH_DAYS` | `30` | Background refresh threshold for old snapshots. |
| `LOG_LEVEL` | `INFO` | DEBUG, INFO, WARNING, ERROR, or CRITICAL. |
| `LOG_JSON` | `true` | Emit one JSON object per log line. |
| `ENVIRONMENT` | `production` | Human-readable deployment label included in configuration checks. |

## Testing

The suite is fully offline. It uses temporary SQLite files, an in-memory
`httpx.MockTransport`, an injectable fetch result, frozen clocks, and a mocked Telegram
Bot API session that records outgoing methods. Tests construct real `aiogram` `Update`,
`Message`, and `CallbackQuery` objects and dispatch them through the real Dispatcher and
middleware.

```bash
python -m pytest -q
python -m ruff check .
```

Coverage includes URL canonicalization and tracking removal, SSRF policy, redirect and size
limits, extraction and fallback extraction, sanitizer XSS removal, Markdown preservation,
deterministic tags, WAL and schema initialization, duplicate handling, per-user isolation,
FTS ranking and special-character safety, digest scoring and idempotency, signed reader
links (valid, tampered, expired), API authentication and pagination, highlight validation,
FSM inputs, command and callback flows, delete confirmation, failed fetch retries, allowlist
denial, scheduler job registration, and stale refresh behavior. The CI workflow runs lint
and the full suite on Python 3.11 and 3.12.

## Operations

- **Health.** `GET /healthz` returns `{"status":"ok","database":"ok"}`; it returns 503 when
  the database check fails.
- **Logs.** JSON logs contain timestamps, levels, event names, and bounded context fields.
  Bot tokens and secret-like key/value pairs are redacted.
- **Database.** Back up with `sqlite3 data/bookmarks.db ".backup backup.db"` or stop the
  service and copy the database with its WAL files. Do not commit database files.
- **Startup recovery.** Pending bookmarks older than 15 minutes are marked failed so a
  crash does not leave a permanently "pending" card.
- **Upgrades.** The schema is applied idempotently and recorded in `PRAGMA user_version`;
  unknown newer versions fail fast rather than silently modifying data.
- **Reverse proxy.** Terminate TLS in front of the reader, forward `/healthz`, `/b/`,
  `/api/`, and `/static/`, and keep `WEB_BASE_URL` in sync with the public origin.
- **Read state.** Unread means archived, not read, and not failed. Read means archived with
  a read timestamp. Failed entries stay visible in All saved with a Retry button.

## Limitations

- Only readable HTML is archived. PDFs, video, and JavaScript-only single-page apps may
  fail extraction; the bot records the failure honestly and offers Retry.
- Images are referenced from their original remote URLs after sanitization. The reader does
  not proxy or mirror image bytes, so a reader page can make HTTPS image requests to the
  source and images can disappear independently of the text snapshot.
- SQLite is a single-writer store. Run one bot process per database file; vertical scaling
  and multiple bot replicas are out of scope.
- FTS5 uses the `unicode61` tokenizer, not stemming or synonyms. Search matches prefixes of
  archived words, which is useful for natural queries but not a semantic search engine.
- Reader links expire (seven days by default). Reopen the bookmark from Telegram for a new
  link; there is no separate password login.
- The digest uses one global timezone rather than per-user timezones.
- The dashboard token is operator-level and can address any user id supplied in `user_id`;
  it is intended for a personal deployment, not a multi-tenant public dashboard.
- Only successfully sent digest cards are marked digested. If a card send fails after the
  introduction, the week is still recorded to avoid duplicate introductions, so the failed
  card is retried in a later week rather than on the same run.
- DNS is checked before the HTTP request, but the HTTP client resolves the hostname again
  when connecting. A deliberately rebinding hostname could theoretically pass validation and
  then resolve privately; pinning the validated address is not implemented.

## Design decisions

- **Snapshots over link previews.** The database stores cleaned article HTML and Markdown,
  so the reader and search survive source changes and link rot.
- **Deterministic tags over a model call.** Keyword evidence from the title, headings,
  domain, and body is reproducible, testable, and has no network dependency. Users can
  always edit the result.
- **One SQLite file.** WAL, foreign keys, transactions, FTS5 triggers, and a small
  repository layer keep deployment simple and backups portable.
- **Direct aiogram dispatcher tests.** Real Update payloads through the real middleware and
  routers catch callback-data encoding, FSM, and HTML escaping problems that direct handler
  calls miss.
- **Signed links, not sessions.** The reader has no account system. A per-bookmark signed
  token is narrow, expiring, and easy to revoke by rotating `SIGNING_SECRET`.
- **Fail visibly.** A failed fetch saves the URL with a failure reason and a retry button,
  never fabricated text.

## License

MIT. See [LICENSE](LICENSE).
