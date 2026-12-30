# Codebase Map — SwiftInvite
> Commit: 23987d854af2018a636b21fc43e15bcc119d8cbc · Updated: 2026-07-03 · Lines: 99/400
> Update protocol: engineer updates affected sections after structural
> changes; cartographer rebuilds sections found stale.

## 1. System overview
SwiftInvite is a multi-user FastAPI web app that automates Google Calendar
invitations for a department-structured organization: a user signs in with
Google OAuth, picks departments (or specific members/emails), and the app
creates a Calendar event inviting everyone in those groups. Stack: FastAPI +
Uvicorn, SQLAlchemy 2.0 (SQLite locally, PostgreSQL/Supabase in prod), Jinja2
server-rendered templates with Tailwind (CDN), Authlib for OAuth, Fernet for
token encryption. Runs via `python main.py` locally or `uvicorn main:app` in
Docker on Google Cloud Run.

## 2. Architecture & data flow
Single-process web app; no separate services. Core "create invite" flow:
1. Browser POSTs to `/api/create-invite` (`main.py:607`).
2. `auth.get_current_user` (`auth.py:40`) resolves the session user; `auth.get_user_tokens` (`auth.py:90`) fetches + refreshes decrypted OAuth tokens.
3. Selected departments are expanded to include sub-departments and resolved to attendee emails via `database.get_emails_by_departments` (`database.py:157`) / `get_emails_by_parent_department` (`database.py:582`).
4. `google_calendar_service.create_calendar_event` (`google_calendar_service.py:53`) builds a Calendar service from the access token and inserts the event (Meet conferencing + `sendUpdates='all'`).
5. `database.insert_meeting` (`database.py:315`) persists the meeting (departments/attendees stored as JSON strings).
6. Response returns event link + attendee count to the browser.

## 3. Entry points
| Entry | file:line | Triggered by |
|-------|-----------|--------------|
| FastAPI app + lifespan (DB init, cleanup) | `main.py:45` / `main.py:29` | ASGI server startup |
| Local dev runner | `main.py:1236` | `python main.py` / `run.sh` |
| Container command | `Dockerfile:25` | Cloud Run |
| DB migration script | `init_db.py:11` | manual / deploy |
| CI deploy pipeline | `.github/workflows/deploy.yml:36` | push to `main` |

## 4. Modules

### main.py
FastAPI application: middleware (session, proxy headers, security/no-cache headers `main.py:74`), Pydantic request/response models (`main.py:117`+), and all HTTP routes.
Key files:
- `main.py:200` → auth routes (`/login`, `/auth/google`, `/auth/callback`, `/logout`).
- `main.py:299` / `main.py:332` → HTML pages (dashboard `/`, `/create-invite`).
- `main.py:356`+ → API: CSV upload, members CRUD, departments, `/api/create-invite`, `/api/create-single-invite`, `/api/create-bulk-invite`, meetings CRUD and `/api/test-calendar` (all require sign-in via `auth.get_current_user`), plus public `/api/keep-alive` and `/health`.
Depends on: `database`, `google_calendar_service`, `auth`, `config`, `templates/`.

### auth.py
Google OAuth 2.0 + session management. Authlib client registration (`auth.py:26`), user dependencies (`get_current_user` / `_optional`), token fetch/refresh (`auth.py:120`), and `LOCAL_DEV_MODE` mock-user/token bypass (`auth.py:188`).
Depends on: `config`, `database`. Depended-on-by: `main.py`.

### database.py
Data-access layer over SQLAlchemy. Engine/session setup (`database.py:18`), Fernet token encrypt/decrypt (`database.py:38`), department normalization (`database.py:51`), member/meeting/user/token CRUD, hierarchy resolution (`database.py:550`), meeting visibility check (`database.py:374`), keep-alive ping (`database.py:686`). Meetings soft-delete via `status='deleted'`.
Depends on: `config`, `models`. Depended-on-by: `main.py`, `auth.py`.

### models.py
SQLAlchemy ORM models: `User`, `OAuthToken` (encrypted tokens), `Member` (name/email/department), `Meeting` (departments & attendees as Text/JSON), `KeepAlive`. `models.py:12`+.

### google_calendar_service.py
Google Calendar API wrapper: build service from access token (`:19`), create/update/delete events, timezone lookup from primary calendar (`:37`), connection test. Returns dicts / bool; logs and swallows errors returning `None`/`False`.

### config.py
Env-driven configuration: `DATABASE_URL` (postgres→postgresql fixup + password re-encoding `:22`), Google OAuth creds, `SESSION_SECRET_KEY`, `ENCRYPTION_KEY`, `SCOPES`, `LOCAL_DEV_MODE`. Loads `.env` via python-dotenv.

### templates/
Jinja2 server-rendered UI. `base.html` (layout), `index.html` (dashboard, ~1370 lines with inline JS for members/meetings), `create_invite.html`, `login.html`, `error.html`.

### migrations/
Alembic migrations (`alembic.ini`, `migrations/env.py`). Versions: `fe46f8f59575_initial_schema.py`, `add_role_to_members.py`, `remove_role_from_members.py` (role column was added then removed — current `Member` has no role).

## 5. External deps & integrations
| Dependency | Used for | Wired at |
|------------|----------|----------|
| Google Calendar API (`google-api-python-client`) | create/update/delete events | `google_calendar_service.py:33` |
| Authlib (`authlib`) | Google OAuth login | `auth.py:26` |
| SQLAlchemy + psycopg2 | ORM, SQLite/Postgres | `database.py:18` |
| Alembic | schema migrations | `init_db.py:15` |
| cryptography (Fernet) | encrypt stored OAuth tokens | `database.py:26` |
| Starlette SessionMiddleware | signed session cookies | `main.py:55` |
| Google Cloud Run + GitHub Actions | build/deploy | `.github/workflows/deploy.yml:36` |

## 6. Conventions & patterns
- DB access always via the `get_db()` context manager (`database.py:29`); functions return plain dicts/lists, not ORM objects (except user/token helpers). Example: `database.py:188`.
- Route handlers depend on `auth.get_current_user` for protected endpoints, including CSV upload, departments, members (including `GET /api/members` and `DELETE /api/members`) and meetings; `_optional` variant for the public dashboard (`main.py:300`). Of the `/api` routes and `/health`, only `/api/keep-alive` and `/health` are public.
- Errors surface as `HTTPException`; service-layer helpers log with emoji prefixes and return `None`/`False` on failure rather than raising.
- Department names normalized to `"Parent - Child"` form (`database.py:51`); hierarchy derived from the `" - "` separator.
- `LOCAL_DEV_MODE` bypasses OAuth with a mock user everywhere auth is checked.

## 7. Gotchas
- `Meeting.departments` and `Meeting.attendees` are JSON stored in Text columns (`models.py:63`); always `json.dumps`/`json.loads` (`database.py:337`, `:446`).
- Middleware order matters: `SessionMiddleware` must be added before `ProxyHeadersMiddleware` so HTTPS is detected and secure cookies set (`main.py:54`, `:68`).
- Two cleanup semantics collide: `delete_meeting` soft-deletes (`status='deleted'`), but `cleanup_old_meetings` (`database.py:538`) hard-`DELETE`s rows older than N days (default 90 on startup, `main.py:35`).
- Secrets/credentials files (`.env`, `client_secret*.json`, `token.json`, `roster.db`) live in the repo root — do not commit or leak them. The service account JSON file was removed; `roster_template.csv` in `data/rosters/` is the roster template.
- `get_user_by_id`/`get_user_by_email` return live ORM objects bound to a closed session; only simple attribute access is safe after return.
- SQLite uses `StaticPool` + `check_same_thread=False` (`database.py:20`); prod switches to Postgres purely via `DATABASE_URL`.

## 8. Glossary
- **Member** — a person in the roster (name, email, department); invite target, distinct from an authenticated User.
- **User** — an authenticated Google account that logs in and sends invites.
- **Department hierarchy** — parent/sub-department tree encoded in the name via `" - "` (e.g. `Industrial - Outreach`).
- **Meeting** — a persisted record of a created Calendar event, with its Google `event_id`.
- **Keep-alive** — periodic DB write (`/api/keep-alive`) to prevent managed Postgres from idling/sleeping.
- **LOCAL_DEV_MODE** — env flag that mocks auth so the app runs without real Google OAuth.
