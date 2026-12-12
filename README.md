# Aasha · ಆಶಾ — civic issues, by voice

**Speak up for your street.** Aasha lets any citizen report a pothole, garbage pile, broken streetlight or
sewage overflow just by *talking* in their own language, and then tracks it until the community
confirms it is fixed.

**Languages** (chosen at sign-up, changeable any time; spoken language is also auto-detected per turn):
* **With an LLM key:** all 12 — English, ಕನ್ನಡ, हिन्दी, தமிழ், తెలుగు, മലയാളം, मराठी, বাংলা, ગુજરાતી, ਪੰਜਾਬੀ,
  ଓଡ଼ିଆ, اردو — understood (including mixed-in English) and answered natively by the agent.
* **With no key at all:** English, Kannada and Hindi via the built-in rule engine (reply templates,
  localized category names); other languages get English replies.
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
* `GET /api/issues` (filters: status, category, state, district, city, area_id, mine, bbox, q, sort)
* `POST /api/issues/reports` (dedup), `DELETE /api/issues/reports/{id}` (withdraw within window)
* `GET|PATCH /api/issues/{id}`, `POST /api/issues/{id}/votes`, `GET /api/issues/nearby`
* `POST /api/issues/uploads`, `GET /api/issues/categories | areas | geocode | digests/preview | directory/coverage`,
  `GET /api/issues/{id}/responsible`
* `GET /api/agent/config`, `POST /api/agent/turn | stt | tts`
* `GET /api/analytics/summary | timeseries | filters | export.csv`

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
* **Bootstrap** loads Bengaluru automatically (`BOUNDARIES_AUTOLOAD`); offline, the app still starts.
```bash
make boundaries                                   # all datasets, LGD state codes in BOUNDARIES_STATES (29 = Karnataka)
make boundaries DATASETS=sbm_wards STATES=all     # every state (~70k wards)
make boundaries-status                            # loaded versions
```
API: `GET /api/issues/wards?min_lat&min_lng&max_lat&max_lng&zoom` (GeoJSON simplified to the zoom level, with
open-complaint counts), `GET /api/issues/wards/at?lat&lng`, `GET /api/issues/wards/{id}` (public ward stats),
`GET /api/issues/boundaries` (sources for attribution); `GET /api/issues?ward_id=`.
Boundaries are for routing complaints, not legal authority.

## Responsible-office directory
Production practice, applied even while few contacts are known (details: `services/issue_service/reference/directory/README.md`):
* **Structure is generated, not typed.** Offices (5 corporations → 10 zones → 369 ward offices) and the wards
  each covers are built from the GBA ward layer; each office gets the standard posts from
  `position_templates.csv` (ward Assistant Engineer, zone Executive Engineers, Joint Commissioner,
  Commissioner...). Jurisdiction is keyed by the ward's stable id, so boundary reloads keep the routing.
* **Mail goes to the post, not the person.** A transfer changes one contact row; routing doesn't change.
* **Admins maintain contacts and routing by file upload** (Profile → Admin, `role=admin`): the page shows
  each file's columns, required fields, allowed values and an example, offers an empty template and the
  current data as CSV; an upload is validated and previewed (dry run) before it is applied.
* **Contacts are data with provenance.** Rows carry `source_url`, `verified_at`, `verified_by` and a status;
  one bad row (a verified contact without source or date, an unknown post, a fake address) rejects the whole
  file, with errors by spreadsheet line.
* **Only verified contacts receive mail.** Others show as "contact not verified" and their complaints are held
  for review. In demo mode every unfilled post gets a stable fictional name and `DIRECTORY_DEMO_EMAIL`.
* **Audited and transparent.** Every sync and upload is recorded (who, when, what changed, the file itself);
  `/api/issues/directory/coverage` publishes how many posts per corporation have verified contacts.

Status today: the structure is real (GBA 2025), the post titles follow BBMP practice and need confirming with
each corporation, and **no contact is verified yet**. The public lists we found predate the 2025
restructuring, conflict with each other, and mostly hold officers' personal phone numbers and
gmail addresses. Pilot contacts should come from the corporations or zone offices (or an RTI request),
be uploaded on the Admin page with their source.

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
