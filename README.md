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
* **Accountability.** Responsible-officer directory (demo data modelled on lgdirectory.gov.in) per area
  and department; digest preview of the daily mail to local officers and monthly mail to senior officers
  (`/api/issues/digests/preview`); dashboard across India with region / category / period / "reported by me"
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
| `issue-service` | categories, areas, officers, issues, reports, votes, events, photos | all lifecycle rules (`app/service.py`) |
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
* **Geo.** Haversine distance in SQL with a lat/lng bounding-box prefilter (stock multi-arch Postgres).
  PostGIS `ST_DWithin` + GiST is the drop-in upgrade for scale. Reverse geocoding: `local` (nearest seeded
  locality, offline) or `nominatim` (OpenStreetMap).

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
* `POST /api/issues/uploads`, `GET /api/issues/categories | areas | officers | geocode | digests/preview`
* `GET /api/agent/config`, `POST /api/agent/turn | stt | tts`
* `GET /api/analytics/summary | timeseries | filters | export.csv`

## Local development
```bash
docker compose up -d --build          # backend + gateway on :3000
cd frontend && npm install && npm run dev   # hot-reload UI on :5173 (proxies /api to :3000)
```

## Scaling path (beyond the prototype)
Alembic migrations instead of `create_all`; streaming replies (start speaking the first sentence while the
model is still writing); LLM tracing/evals (OpenTelemetry / LangSmith) and a regression suite of recorded
conversations; checkpoint retention job; PostGIS geography + GiST; read replica / event stream for
analytics; Redis cache for categories & sessions; scheduled digest mailer (arq/APScheduler + SMTP);
real SMS OTP; LGD boundary import for state → district → ward lookups; authority onboarding with
verified jurisdiction-based access.

## Data notice
All officer names, emails and demo citizens are **fictional**. Area coordinates are approximate.
Aasha does not submit to any government system in this prototype.
