# Aasha · ಆಶಾ — civic issues, by voice

**Speak up for your street.** Aasha lets any citizen report a pothole, garbage pile, broken streetlight or
sewage overflow just by *talking* in their own language, and then tracks it until the community
confirms it is fixed.

**Languages** (chosen at sign-up, changeable any time; spoken language is also auto-detected per turn):
* **With an LLM key:** all 12 — English, ಕನ್ನಡ, हिन्दी, தமிழ், తెలుగు, മലയാളം, मराठी, বাংলা, ગુજરાતી, ਪੰਜਾਬੀ,
  ଓଡ଼ିଆ, اردو — understood (including mixed-in English) and answered natively by the agent.
* **With no key at all:** English, Kannada and Hindi via the built-in rule engine (reply templates,
  localized category names); other languages get English replies.
* **Screens:** every citizen screen is translated into all 12 (Urdu lays out right-to-left). Tamil, Telugu,
  Malayalam, Marathi, Bengali, Gujarati, Punjabi, Odia and Urdu are machine-drafted and need review by
  native speakers before launch. The admin panel is English only. See [Screen translations](#screen-translations).
  Registry: `services/common/aasha_common/languages.py` — adding a language is one entry.

Built for *India Runs on Voice* (Scaler × Wispr Flow) — Track 01 · Civic services · Bengaluru brief.

> [!IMPORTANT]
> **Use a Gemini API key for the full experience.** Without one, Aasha still runs, but on a basic offline
> rule engine (English / Kannada / Hindi keywords only). With a key she becomes the real AI agent: she understands
> free, code-mixed speech in 12 Indian languages, answers questions about your complaints, and drafts, edits and
> updates them for you.
>
> 1. Get a free key at **https://aistudio.google.com/apikey**
> 2. Put it in a `.env` file next to `docker-compose.yml`:
>    ```bash
>    echo "GEMINI_KEY=your-key-here" > .env
>    ```
> 3. `docker compose up --build`. Check it's active: `curl localhost:3000/api/agent/config` should show
>    `"provider": "gemini", "available": true`.
>
> OpenAI-compatible and Anthropic keys work too (see `.env.example`).

```bash
git clone <this repo> && cd aasha
echo "GEMINI_KEY=your-key-here" > .env   # recommended (optional: the app also starts with no .env at all)
docker compose up --build
open http://localhost:3000                # demo login: 9000000001 … 9000000004, OTP 123456
```

> Use Chrome or Edge for the built-in (free) speech recognition. Microphone and location work on
> `localhost` without HTTPS.

**First start takes a few minutes and needs internet.** Docker builds the images (measured at about
2.5 minutes with cached base images; longer on a new machine while they download). Then a one-shot setup
job runs, measured at about 1.5 minutes:
1. creates the database;
2. adds demo data;
3. downloads the ward maps for India (~65 MB, pinned by checksum, cached in a Docker volume);
4. loads ~68,000 wards;
5. generates the officer directory (demo placeholders).

Follow it with `docker compose logs -f issue-migrate`; the app answers once it finishes. Later starts take
seconds: the maps are cached, and the directory is regenerated only when its inputs change (new
boundaries, edited `reference/directory/*.csv`, or demo settings). No `.env` is needed: login code
`123456`, mail saved as files, demo donations, and the rule-based assistant. Offline, the app still
starts; complaints then use the nearest known locality instead of ward boundaries.

### Try it: demo accounts and pages

Log in with any demo number; the login code is always **`123456`** (demo numbers never send an SMS).

| Phone | Account | Use it for |
|---|---|---|
| `9000000001` | **Admin** (`kengeri_kavya`) | Everything a citizen can do, plus the admin page |
| `9000000002` | Citizen (`ravi_rides`) | Reporting, voting, "I see this too" |
| `9000000003` | Citizen (`jayanagar_jyothi`) | A second reporter for the same problem |
| `9000000004` | Citizen (`whitefield_wasim`) | A third reporter |

| Page | URL | What's there |
|---|---|---|
| Speak (home) | http://localhost:3000/ | Report or ask by voice, or type |
| My issues | http://localhost:3000/mine | Your complaints, status, votes |
| Map | http://localhost:3000/map | Open and fixed complaints, ward boundaries |
| Region pages | http://localhost:3000/regions/IN | India → state → district → city → ward, scorecard images |
| Dashboard | http://localhost:3000/dashboard | Charts and CSV export |
| **Admin** | **http://localhost:3000/admin** | Coverage, digests ("send now"), funds, officer contacts and routing uploads, upload history (log in as `9000000001`; also Profile → Admin) |
| Support | http://localhost:3000/support | Donate (demo or Razorpay test mode) |
| Transparency | http://localhost:3000/transparency | Public ledger of donations and spending |

In Razorpay test mode, pay with Netbanking → any bank → **Success** (or test card `4100 2800 0000 1007`,
any CVV, any future expiry). No money moves.

To make another account an admin: `docker compose run --rm user-migrate python -m app.cli grant-admin PHONE`,
then log in again.

---

## What it does

| Voice function | Example (EN) | Example (ಕನ್ನಡ / हिन्दी) |
|---|---|---|
| **Register a complaint** – Aasha extracts title, category, severity and location, reads it back, lets you edit (by voice or form, drag the map pin, add a photo) and posts only after you confirm. "Yes / ok post it / ಹೌದು / ಸರಿ" are fuzzy-matched. | "There's a big pothole near Kengeri bus stand, it's dangerous" → "yes post it" | "ಬಸ್ ನಿಲ್ದಾಣದ ಹತ್ತಿರ ದೊಡ್ಡ ಗುಂಡಿ ಇದೆ" → "ಹೌದು" |
| **List my complaints & status** | "Show my complaints" | "ನನ್ನ ದೂರುಗಳನ್ನು ತೋರಿಸಿ" |
| **Mark resolved / unresolved** – Aasha finds which of *your* complaints you mean, asks to confirm, records your vote | "My garbage complaint is fixed" | "ನನ್ನ ಕಸದ ದೂರು ಪರಿಹಾರವಾಗಿದೆ" |

### Core rules
* **Issues vs reports.** One real-world problem = one *issue*; each citizen's submission = a *report*.
  A new report of the same category within that category's **radius** (pothole 30 m, garbage 75 m,
  water 100 m…) and **time window** (7–30 days) joins the existing issue and raises its reporter count —
  no duplicates.
* **Community resolution.** Only citizens who reported an issue can vote *resolved / not resolved*.
  Each reporter's latest vote counts; the **majority** decides. Every vote and status change is kept
  (append-only), so "closed by mistake" and "it came back" are handled — reporting a resolved issue
  again automatically reopens it.
* **No deletion.** Nobody can delete an issue. A reporter may withdraw *their own* report only within the
  category's deletion window (6–24 h); afterwards it is permanent.
* **Privacy.** Phone number and real name stay private. Only the unique nickname is public.
  **Reputation** grows with activity (+10 new issue, +5 confirming one, +2 verifying status).
* **Accountability.** Every complaint resolves to the posts responsible for it (ward → zone → corporation, by
  category; water goes to BWSSB) and shows them on the issue page. Digests go to the first post with a
  **verified** contact; nothing is mailed to a guessed address (see *Responsible-office directory*). Digest
  preview: `/api/issues/digests/preview`; dashboard across India with region / category / period / "reported by me"
  filters and **CSV export** for journalists and content creators.

---

## Architecture

```
Browser (React, Web Speech API, Leaflet)
        │  :3000
   ┌────▼─────┐   nginx gateway: serves the SPA, routes /api/*
   │   web    │
   └┬───┬───┬─┴──────────┐
    │   │   │            │
 user  issue  agent   analytics      (FastAPI, fully async, one image recipe)
    │   │   │  │         │
    │   │   │  └─► LLM / STT / TTS providers (optional, pluggable)
    │   │   └────► issue-service API (forwards the user's token)
    └───┴────────► PostgreSQL ◄──────┘ (analytics: read-only)
```

| Service | Owns | Notes |
|---|---|---|
| `user-service` | users, OTP challenges, reputation ledger | JWT issuer; OTP provider pluggable (`mock`, `log`) |
| `issue-service` | categories, areas, ward boundaries, responsible-office directory, issues, reports, votes, events, photos | all lifecycle rules (`app/service.py`); ward ETL (`app/boundaries.py`) |
| `agent-service` | conversation memory (LangGraph checkpoints) | LLM tool-calling agent + offline rule engine; STT/TTS adapters |
| `analytics-service` | nothing (read-only SQL) | dashboard, time series, CSV |

* **LLM agent with tools.** With a key, every turn goes to a tool-calling agent (LangGraph ReAct loop,
  `services/agent_service/app/agent/`). The model decides what to do; the tools do it, each validating its
  arguments against live data and calling issue-service with the user's token, so every rule (dedup, who may
  vote, deletion window) is enforced in one place:

  | Tool | Purpose |
  |---|---|
  | `my_complaints(status, category)` | the user's complaints: status, reporters, votes, dates |
  | `complaint_details(code)` | one complaint with history, the user's vote, withdraw window |
  | `search_complaints(area, category, status)` / `nearby_complaints` | community questions |
  | `draft_complaint` / `update_draft` | prepare a complaint (locality, duplicates nearby) |
  | `propose_status_update` / `propose_withdrawal` | prepare a vote / withdrawal |
  | `confirm_pending_action` / `cancel_pending_action` | execute or drop the prepared action |

  **Writes are two-phase and enforced in code:** a prepared action is shown to the user (draft card / buttons)
  and `confirm_pending_action` refuses unless it was created in an *earlier* turn, so no utterance or injected
  text can make the model post, vote or withdraw without the user's explicit answer. Replies are produced in
  the user's language and normalised for speech; titles are stored in English (for officials) and in the
  user's language.
* **Conversation memory.** LangGraph's Postgres checkpointer keeps each conversation (thread =
  user + conversation id), trimmed to recent turns, so any replica serves any turn and follow-ups like
  "which ones are still pending?" just work.
* **Works without AI.** With no key, or while the provider fails (a circuit breaker stops calling a provider
  that returns auth/billing/outage errors), a deterministic rule engine (`app/rules.py`, English / Kannada /
  Hindi keyword + fuzzy matching via RapidFuzz) answers the same API. The agent's memory is kept in sync, so
  the conversation continues when the LLM is back.
* **Wards (PostGIS).** Every complaint is placed in the ward whose boundary contains it (`ST_Covers` on a
  GiST index), so it can be routed to that ward's office. The ward is stored on the issue when it is filed and
  kept when ward maps are redrawn (open issues move to the new map; resolved ones keep their history). Outside
  every loaded ward, the nearest locality is used and the ward shows as unknown. See *Ward boundaries* below.
* **Geo.** Duplicate detection uses haversine distance with a lat/lng bounding-box prefilter. Localities:
  `local` (nearest seeded locality, offline) or `nominatim` (OpenStreetMap).

### Everything swappable (env vars, see `.env.example`)

| Concern | Options | Default |
|---|---|---|
| LLM (tool calling) | `gemini` · `openai` (any OpenAI-compatible: OpenAI, Groq, OpenRouter, Ollama) · `anthropic` · `none` | `auto` = first key found, else rule engine |
| Speech-to-text | `browser` (Web Speech API) · `gemini` · `sarvam` · `openai` | `browser` |
| Text-to-speech | `browser` (speechSynthesis) · `gemini` · `sarvam` | `browser` |
| Photo storage | local volume · S3 / S3-compatible (set `S3_BUCKET`) | local |
| Geocoder | `local` · `nominatim` | local |
| OTP | `mock` (shows code — demo) · `log` | mock |

Users can also switch the speech engines at runtime in **Profile → Voice settings** (only engines with a
configured key are offered; the browser engine is always available).

## API (via the gateway)
Each service also serves OpenAPI docs at `/docs` inside the Docker network.

* `POST /api/users/auth/register | login | verify`, `GET /api/users/me`, `GET /api/users/leaderboard`
* `GET /api/issues` (filters: status, category, region, state, district, city, area_id, ward_id, mine, ids, code,
  bbox, q, sort; cursor-paginated), `GET /api/issues/map` (viewport: complaints zoomed in, grid counts zoomed out),
  `GET /api/issues/{id}/events` (history, cursor-paginated), `GET /api/issues/regions/{code}/children/{kind}`
* `POST /api/issues/reports` (dedup), `DELETE /api/issues/reports/{id}` (withdraw within window)
* `GET|PATCH /api/issues/{id}`, `POST /api/issues/{id}/votes`, `GET /api/issues/nearby`
* `POST /api/issues/uploads`, `GET /api/issues/categories | areas | geocode | digests/preview | directory/coverage`,
  `GET /api/issues/{id}/responsible`
* `GET /api/agent/config`, `POST /api/agent/turn | stt | tts`
* `GET /api/analytics/summary | timeseries | filters | export.csv` (streamed)
* `GET /api/funds/ledger`, `GET /api/funds/ledger/donations | ledger/spending` (cursor-paginated), `ledger.csv` (streamed)

**Pagination.** Lists that grow without limit use cursor (keyset) pagination, the same way in every service
(`services/common/aasha_common/pagination.py`):

* **Response:** `{"items": [...], "next_cursor": "..." | null, "total": n | null}`. To get the next page, pass
  `next_cursor` back as `?cursor=`; `null` means the last page. `limit` defaults to 20 and is capped at 100.
* **Why cursors, not OFFSET:** the cursor is an opaque token holding the last row's sort keys. The next page is
  `WHERE (keys…, id) < (cursor) ORDER BY keys… DESC, id DESC`, an index seek at any depth that never repeats or
  skips rows when new ones arrive. Every sort ends with the unique `id` to break ties, and matching indexes exist
  (migration `0011`).
* **Bad cursors:** a cursor is tied to its sort; a tampered, stale or wrong-sort cursor returns 400.
* **Totals:** counting is a full scan, so `total` is only computed on request (`include_total=true`, first page).
* **Not paginated:** small or ranked lists (categories, leaderboard top 50, place search, nearby duplicates) and
  map data, which is bounded by the visible area. CSV exports stream rows from a server-side cursor instead of
  building the file in memory.

## Phones: installable app and voice everywhere

**Install.** Aasha is a Progressive Web App: Chrome and Edge on Android and desktop offer "Install app"
(Profile → Aasha on your phone). On iPhone and iPad it is Share → Add to Home Screen. Installed, it opens full
screen from the home screen like any app.

* **Offline shell:** a Workbox service worker (`vite-plugin-pwa`) precaches the app shell, fonts, icons and every
  language catalogue, so the app opens without a network and shows an offline notice. API responses are never
  cached: complaint data must be current, and some of it is personal. Map tiles get a small cache (400 tiles, 7 days).
* **Updates:** a new deploy shows "A new version of Aasha is ready · Update" instead of mixing two versions
  in one tab; open apps check hourly. nginx serves `sw.js`, the manifest and `index.html` with `no-cache`, and
  hashed `/assets/*` as immutable, so phones pick up releases.
* **Icons:** `frontend/public/icons/` (192/512, a maskable 512 for Android shapes, a 180 apple-touch-icon).
  Service workers need HTTPS in production (localhost is exempt).

**Voice on every browser.** Speech input has two engines:

| Engine | Where | Cost |
|---|---|---|
| Browser (Web Speech API) | Chrome, Edge, Android | free; words appear as you speak |
| Server (`/api/agent/stt`, Gemini / Sarvam / OpenAI) | Safari, iPhone/iPad, Firefox, installed iPhone app | per request |

* **Automatic choice:** `STT_PROVIDER=auto` (the default) picks the browser engine where it is dependable and
  the server engine elsewhere. Users can still pick one in Profile.
* **Recording (server engine):** the app records, stops by itself after 1.5 s of silence (or 8 s with no speech,
  or 60 s at most), converts to 16 kHz mono WAV and uploads it.
* **Server checks:** the server rejects uploads that are too large (413), not PCM WAV (415), or too short or
  too long, before calling any paid vendor. It then tries each configured engine in `STT_SERVER_ORDER` until
  one succeeds, and logs the provider, duration and latency.
* **Spoken replies on iPhone:** Safari only plays sound a tap started, so the first tap unlocks one shared
  audio player and the speech synthesiser, and every reply reuses them.
* **Abuse limits:** the gateway limits each IP to 12 speech requests a minute (burst 6) and 30 assistant turns a
  minute (burst 10), returning 429, which the app shows as "please wait a minute". Speech uploads are capped at 5 MB
  at the edge.

## Local development
Everything runs in Docker; no local Python needed.
```bash
make up                                     # = docker compose up -d --build (backend + gateway on :3000)
cd frontend && npm install && npm run dev   # hot-reload UI on :5173 (proxies /api to :3000)
make test                                   # ruff + every backend test suite (throw-away Postgres)
make lint                                   # ruff only
```

### Database migrations
Each service that owns tables (`user-service`, `issue-service`) has its own Alembic migrations
(`services/<service>/migrations/`) and version table, because the services share one database but each owns
only its tables. Migrations and seeding run as one-shot jobs (`user-migrate`, `issue-migrate`) before the
services start, never inside the web process:
```bash
make migrate                                          # apply pending migrations
make revision SERVICE=issue MSG="add officer replies" # autogenerate a migration after changing models
docker compose run --rm issue-migrate python -m app.cli seed   # re-run idempotent seeding
```
A database created before migrations existed is detected and stamped at the baseline (no data loss).

### Tests
| Suite | What it proves |
|---|---|
| `user-service` | OTP sign-up/login, lockout after wrong codes, single-use OTP, phone normalisation, unique nicknames, phone/real name never public, reputation never negative |
| `issue-service` | dedup by radius / category / time window, **6 simultaneous reports → 1 issue**, only reporters vote, majority + history, a fresh sighting reopens a "fixed" issue, withdrawal window, no deletion, edit rights, filters; **wards**: load repairs / dedupes / filters and refuses unpinned files, point-in-ward routing, open issues follow redrawn wards while resolved ones keep theirs, map layer + ward stats |
| `agent-service` | a scripted model that tries to post in the same turn it drafted is **refused by code**; posting only after the user's "yes"; draft-card edits are what gets posted; provider failure → rule engine + circuit breaker |
| `analytics-service` | filters are bound SQL parameters (injection-safe); "reported by me" needs login |

Integration suites run against a real Postgres, migrated with the real migrations. CI
(`.github/workflows/ci.yml`) runs lint, all suites, the frontend type-check/build and a fresh-clone boot.

### Observability
* `GET /health` (liveness) and `GET /ready` (dependencies reachable: database, or issue-service for the
  agent) on every service; compose health checks use them.
* FastAPI's native OpenTelemetry instrumentation: HTTP metrics at `/metrics` (Prometheus format) on each
  service's internal port; OTLP traces when `FASTAPI_OTEL_AUTO_CONFIGURE=true`. The public gateway routes
  only `/api/*`, so none of these are exposed.
* Every request carries an `X-Request-ID` (accepted, generated if missing, returned, forwarded from the agent
  to issue-service) that appears on every log line; `LOG_FORMAT=json` for log shippers.

## Ward boundaries
| Dataset (key) | Coverage | Source · licence |
|---|---|---|
| `gba_wards_2025` | Bengaluru: 369 wards, 5 city corporations (GBA delimitation notified Nov 2025), Kannada names | Greater Bengaluru Authority via [OpenCity](https://data.opencity.in/dataset/gba-wards-delimitation-2025), compiled by [bharatlas](https://bharatlas.com/view/wards_bengaluru_gba) · CC0-1.0 |
| `sbm_wards` | Urban wards across India (~70k, 3,300 towns; not WB, Tripura, Mizoram, Manipur) | Swachh Bharat Mission (Urban), compiled by [bharatlas](https://bharatlas.com/view/sbm_wards) · CC0-1.0 |

How they are handled (`services/issue_service/app/boundaries.py`):
* **Pinned and verified.** Each dataset is pinned by URL + SHA-256; a changed upstream file is refused until
  the pin is updated on purpose. Files are cached in the `boundaries` Docker volume, never committed.
* **Versioned load.** GeoParquet is staged with `COPY`, then published in SQL: invalid shapes repaired
  (`ST_MakeValid`), polygons only, empties and duplicates dropped, inserted as a *new* dataset version; the
  previous version is retired, not deleted. A load report lists counts per state, repairs and drops.
* **Quality rules.** SBM rows without a ward number are skipped (they are locality fragments, e.g. 480 extra
  "wards" for Mangalore), and BBMP's old 198-ward map in SBM is superseded by GBA 2025. City layers have
  priority over the all-India layer where both cover a point.
* **Bootstrap** loads urban wards for all of India plus Bengaluru's newer GBA 2025 map (`BOUNDARIES_AUTOLOAD`,
  `BOUNDARIES_STATES=all`). The first start takes a while (see Quick start); offline, the app still starts.
* **State-aware versions.** A load records which states it covered, so loading more states later is a new version
  rather than "already loaded".
```bash
make boundaries                                   # all datasets for BOUNDARIES_STATES (default: all of India)
make boundaries DATASETS=sbm_wards STATES=27,33   # only some states (LGD codes: 27 Maharashtra, 33 Tamil Nadu)
make boundaries-status                            # loaded versions
```
API: `GET /api/issues/wards?min_lat&min_lng&max_lat&max_lng&zoom` (GeoJSON simplified to the zoom level, with
open-complaint counts), `GET /api/issues/wards/at?lat&lng`, `GET /api/issues/wards/{id}` (public ward stats),
`GET /api/issues/boundaries` (sources for attribution); `GET /api/issues?ward_id=`.
Boundaries are for routing complaints, not legal authority.

## Responsible-office directory (all of India)
Production practice, applied even while few contacts are known (details: `services/issue_service/reference/directory/README.md`):
* **National structure, generated, not typed.** From the loaded ward maps and the state/district list:
  * an office for every **state and union territory**, the top of escalation (Urban Development / Municipal Administration);
  * an office for every **district**, which handles rural complaints that fall outside any city or town ward;
  * an office for every **city and town** (3,300+ urban local bodies). **Corporations** also get a ward office
    per ward (and zones where the map has them). **Municipalities and town panchayats** get one office
    covering all their wards.

  Each office gets the standard posts for its kind from `position_templates.csv`. Today that is about 14,700
  offices and 60,000 posts. Jurisdiction is keyed by the ward's stable id, so boundary reloads keep the routing.
* **Body type is inferred, then corrected.** Source names are inconsistent ("(M Corp.)", "(Imc)", "(Cmc)", "(Tp)"),
  so corporation vs municipality is inferred from the name and size. `body_overrides.csv` fixes any mistakes.
* **Routing is layered:** national defaults (`*`), overridden per state (`IN-27`), city authority (`GBA`) or
  body. Example: water goes to the city's own water engineers everywhere, but to BWSSB in Bengaluru.
* **Escalation chain:** ward → zone → city or town (or a separate agency, or the district for rural areas)
  → state. Department posts come before general posts at each level.
* **City-specific detail is an override, not the base.** Bengaluru's five GBA corporations and BWSSB are
  explicit agencies in `agencies.csv`. Any city can get the same treatment.
* **Mail goes to the post, not the person.** A transfer changes one contact row; routing doesn't change.
* **Admins maintain contacts and routing by file upload** (Profile → Admin, `role=admin`):
  * the page shows each file's columns, required fields, allowed values and an example;
  * contacts are exported one state at a time;
  * an upload is validated and previewed (dry run) before it is applied;
  * "replace" only clears contacts within the states the file covers.
* **Uploads change only what they name.** Only the posts in the file change; a column left out keeps its stored
  value, a blank cell in an included column clears it.
* **Contacts are data with provenance.** Rows carry `source_url`, `verified_at`, `verified_by` and a status.
  One bad row (a verified contact without source or date, an unknown post, a fake address) rejects the whole
  file, with errors by spreadsheet line.
* **Only verified contacts receive mail.** Others show as "contact not verified" and their complaints are held
  for review. In demo mode every unfilled post gets a stable fictional name and `DIRECTORY_DEMO_EMAIL`.
* **Audited and transparent.** Every sync and upload is recorded (who, when, what changed, the file itself).
  `/api/issues/directory/coverage` publishes coverage per state.

Status today: the structure is real for every state, but post titles are generic and need confirming per state,
and **no contact is verified yet**. Known gaps:
* The national ward map doesn't cover some states (e.g. Manipur, Mizoram, Tripura; West Bengal only partly).
  Complaints there go to the district office.
* Rural complaints reach a district only when they are near a known locality. A district boundary layer is the
  next step, so that every point in India resolves to a district.

## Digests (mail to the responsible posts)
* **Automatic sending is off by default** (`DIGEST_AUTO_SEND=false`): digests go out only when an admin sends
  them from Admin → Digests. With it on, the schedule below runs.
* **Daily, 08:00 IST:** each post that is the first deliverable recipient for open complaints gets one mail: totals
  (open, new today, over 30 days, citizens affected), then each complaint: new first, then longest pending.
  Each entry shows its photo, ward, address, days open, number of citizens, and links to its public page
  and the map.
* **Monthly, on the 1st:** zone Joint Commissioners and corporation Commissioners get last month's record:
  opened, resolved, still pending, median days to fix, a per-ward table and the 10 oldest pending.
* **Format:** HTML with a plain-text alternative, plus the full list as a CSV attachment for spreadsheets.
  **Photos are links, not attachments:** hosted photos (S3/CDN) are `<img src>` URLs; while
  `PUBLIC_BASE_URL` is localhost they are embedded inline, because a mail client can't reach your machine.
  Citizens' names and phone numbers are never included.
* **Reliable delivery:** digests are rendered once into a transactional outbox (`outbound_mails`), and the
  `issue-worker` sends them with retries and backoff. Each period is claimed once (`digest_runs`), so
  restarts and extra workers never double-send. Permanent rejections are not retried; admins can retry them.
* **Transports:** `MAIL_TRANSPORT=outbox` (default; `.eml` files in the `mail-outbox` volume, nothing
  sent), `smtp` or `ses`.
* **Admin → Digests:** shows who gets what, the exact mail, a "queue now" button and delivery status.
  CLI: `python -m app.cli digest preview|run daily|monthly`.

## Public region pages
* **Pages:** `/regions` covers all of India, with search for any state, district, city or town;
  `/regions/<code>` covers one place. Each page shows:
  * open and resolved counts and the share fixed;
  * median days to fix, complaints pending over 30 days, and reopened false fixes;
  * the longest-pending complaints, a 12-month reported-vs-fixed chart and a breakdown by category;
  * the places one level down, ranked by open complaints;
  * the office complaints go to, plus a Share button.
* **Codes** are the directory's office codes, so a page and the office that answers for it share one id:
  `IN` (India), `IN-29` (a state), `DIST-29-bengaluruurban`, `ULB-802814` (a city or town),
  `GBA` / `GBA-5` (city authority and corporation), `W-<ward id>`.
* **Every complaint rolls up** ward → city → district → state → India. Rural complaints roll up through
  their district. Each issue stores its state, district and city codes (indexed), so each page is a
  single aggregate query at national scale.
* **Linked from:** every complaint (breadcrumb), the dashboard ("By place") and the map (click a ward).
* **API:** `GET /api/issues/regions/{code}`, `GET /api/issues/regions/search?q=`. After loading new
  boundaries, recompute with `python -m app.cli regions refresh`; bootstrap and `boundaries load` do it
  automatically.

## Login codes (SMS)
* **Delivery:** `OTP_PROVIDER=sns` sends the code by SMS through Amazon SNS on the transactional route.
  `mock` and `log` are for development and refuse to start in production.
* **Safeguards:**
  * codes are random, stored only as a keyed hash, valid 10 minutes, and burnt after 3 wrong tries;
  * 30 s resend cooldown; at most 5 codes per number an hour and 10 a day, and 20 per network (IP) an hour;
  * requests for the same number are serialised, so concurrent calls can't slip past the limits;
  * every send is logged (`otp_sends`) with phones and IPs stored only as keyed hashes;
  * a failed SMS stores no code and tells the user to retry; SNS isn't retried automatically, since a
    retried publish can send the SMS twice.
* **Test numbers** (`OTP_TEST_NUMBERS`) always use a fixed code and get no SMS: demo accounts and store
  reviewers. In development, the demo accounts are test numbers automatically.
* **India (TRAI DLT):** before real users, register the entity, the `AASHA` header and the message template
  with a DLT operator, then set `SMS_ENTITY_ID` and `SMS_TEMPLATE_ID`. The registered template is:
  `{#var#} is your Aasha verification code. It expires in {#var#} minutes. Do not share it with anyone. -Aasha`
* **SNS sandbox:** a new AWS account only delivers to numbers verified in the SNS console, with a small
  monthly spend limit. Request production access before launch.

## Points, levels and badges (verified outcomes only)
* **Earned for what other citizens verify, never for a bare action:**

  | Points | For |
  |---|---|
  | 10 | your report was confirmed by another citizen |
  | 3 | you independently confirmed a complaint |
  | +5 | photo evidence on a confirmed report |
  | 15 | a complaint you reported was fixed (its reporters voted it resolved) |
  | 3 | your vote matched what citizens confirmed |
  | 5 | you caught a complaint wrongly marked fixed |

  Filing a report alone earns nothing, so spam pays nothing. Withdrawing a report reverses what it earned.
  There's a daily cap of 100 points.
* **Event-driven and exactly-once:**
  * issue-service writes domain events (`report.created`, `report.withdrawn`, `issue.resolved`,
    `issue.reopened`) to a transactional outbox, in the same transaction as the change;
  * `issue-worker` relays them in order, retrying until delivered;
  * user-service applies each event once (inbox table) into an append-only points ledger, unique per
    (user, rule, ref), so an award can't be granted twice;
  * a user's total is always the ledger sum;
  * history from before the outbox is backfilled idempotently (`python -m app.cli events backfill`).
  The HTTP relay can be swapped for a broker (Redis Streams, Kafka) without changing producers or the consumer.
* **Levels:** Newcomer → Contributor (25) → Active citizen (100) → Neighbourhood champion (300) → Civic leader
  (750) → City champion (2000).
* **Badges:** bronze, silver and gold tiers, counted from the ledger, permanent once earned:
  Eyes on the street, Got it fixed, Second voice, Photo proof, Honest verifier, Watchdog, Across the city.
* **Leaderboards:** this week, this month (IST) or all time, across India or for one state:
  `GET /api/users/leaderboard?period=week|month|all&state=29`. Your own page: `GET /api/users/me/rewards`.

## Donations and the public ledger (funds-service)
* **Pages:** `/support` (donate) and `/transparency` (every rupee in and out, monthly totals, invoices, CSV).
* **Payments:** the provider's own checkout (UPI, card, netbanking) collects payment details; Aasha never sees
  them. A donation counts only when confirmed server-side, by the signed checkout callback and the signed
  webhook. Both paths are idempotent: an authorised payment is captured, and an amount mismatch fails.
  `FUNDS_PROVIDER=demo` (development only) simulates payments; `razorpay` is the production adapter.
* **Payment modes:** demo, test (`rzp_test_` keys) and live (`rzp_live_` keys). The mode comes from the key,
  every entry records its mode, and the ledger shows only the current mode's money. Test or demo figures can
  never appear in the live ledger. Pages show a "no money moves" banner unless the mode is live. In test mode
  the webhook is optional, and payments are confirmed by asking Razorpay directly. Live mode requires
  `RAZORPAY_WEBHOOK_SECRET`. To test, pay with UPI `success@razorpay` / `failure@razorpay` or a Razorpay test card.
* **Indian sources only (FCRA):** donors declare it, and any payment the provider marks international is refunded.
* **Append-only:** donations only change status; an expense can only be voided with a public reason.
  Amounts are stored in paise. Donor emails are never published; names only when the donor opts in.
* **Admin → Funds:** record an expense with its invoice link, void with a reason, see donor details.
* **Before taking real money:** a registered entity to receive it (Section 8 company or trust), with a
  bank account and PAN. Optionally 12A/80G, so donations are tax-deductible (`ORG_*` settings), then Razorpay KYC.

## Screen translations

* **Catalogues:** one file per language in `frontend/src/i18n/locales/<code>.ts`. `en.ts` defines every key;
  each other file must have exactly the same keys, or the build (`tsc`) fails. English loads with the app;
  other languages load on demand when picked.
* **Messages:** `{name}` placeholders, and `{ one, other }` forms for counts (plural rules come from the
  browser's `Intl.PluralRules`, so each language picks the right form). Use `t("key", { count })` in components.
* **Right-to-left:** languages listed in `RTL` in `frontend/src/i18n/index.ts` (Urdu) set `<html dir="rtl">`.
  Styles use logical properties (`margin-inline-start`, `text-align: start`…) so layouts mirror, and arrow
  icons flip. Charts keep a left-to-right axis on purpose.
* **Category names** (shown on screens and spoken by Aasha) live in `services/issue_service/app/seed_data.py`
  and are applied on every start, so existing databases pick up changes.
* **Adding a language:** add it to the language registry, copy `en.ts` to `<code>.ts` and translate it, add
  its category names, then run `make test` and `npm run build`.
* **Status:** en, kn and hi are reviewed; the other nine are machine-drafted. Fix wording by editing the
  catalogue; no code change needed.

## Scaling path (beyond the prototype)
Streaming replies (start speaking the first sentence while the
model is still writing); LLM evals (LangSmith) and a regression suite of recorded
conversations; checkpoint retention job; vector tiles (PMTiles / ST_AsMVT) for all-India ward maps; read replica / event stream for
analytics; Redis cache for categories & sessions; scheduled digest mailer (arq/APScheduler + SMTP);
real SMS OTP; LGD ward codes joined to ward polygons for officer routing; authority onboarding with
verified jurisdiction-based access.

## Data notice
Demo citizens and demo contacts (`*.invalid`) are **fictional**. Seeded locality coordinates are approximate;
ward boundaries are real public data (see *Ward boundaries*).
Aasha does not submit to any government system in this prototype.
