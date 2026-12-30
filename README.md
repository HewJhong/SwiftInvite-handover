# SwiftInvite

SwiftInvite is a FastAPI web app for a committee. Users sign in with Google, upload a CSV roster of members and departments, and create Google Calendar events that invite everyone in selected departments. Events are created on the signed-in user's own Google Calendar. Members, meetings, users and encrypted OAuth tokens are stored through SQLAlchemy in SQLite locally and PostgreSQL in production.

## Features

- **Google sign-in.** OAuth 2.0 login with Authlib. Sessions use signed cookies, and OAuth tokens are encrypted with Fernet before storage.
- **Dashboard.** Shows member and department counts, the department list, meetings from the last 30 days that the user created or was invited to, and a member table. The table supports search by name, email or department, a department filter, sorting by name, email or department, and adding, editing and deleting members.
- **CSV roster upload.** Upload a CSV with `name,email,department`. The upload replaces the whole member list, lowercases email addresses and normalizes department names to `Parent - Child`. Missing fields, empty files, non-CSV files and non-UTF-8 files are rejected.
- **Department hierarchy.** Departments written as `Parent - Child` are grouped under their parent. Selecting a parent department when creating an invite includes its sub-departments.
- **Create invite.** The invite form sets a title, date, time, duration, platform and description. Google Meet adds Google Meet conferencing through the Calendar API. The other platform choices (Zoom, Discord, Microsoft Teams, In-Person) are recorded in the event description. The organizer is added as an attendee, and events in the past are rejected.
- **Single and bulk invites.** Invite one member, or several selected members, from the dashboard.
- **Meeting management.** The dashboard lists recent meetings and lets the creator edit or cancel them, updating or deleting the Google Calendar event. Cancelling keeps the database row with status `deleted`. Meeting rows older than 90 days are deleted when the app starts, and a sign-in-protected endpoint can run cleanup manually.
- **Health and keep-alive endpoints.** `GET /health` returns the app status. `POST /api/keep-alive` writes a timestamp to the database, and the dashboard has a Keep DB Alive button.
- **Local development mode.** `LOCAL_DEV_MODE=True` bypasses Google sign-in with a mock user and returns a mock calendar token. The dashboard and roster tools work; real Google Calendar calls do not.

## Run Locally

Use Python 3.11, because newer versions can fail to install the pinned packages.
Run these commands in the project folder:

```bash
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp env.local.example .env
python main.py
```

Open <http://localhost:8000>. Press `Ctrl+C` to stop.

The copied `env.local.example` sets `LOCAL_DEV_MODE=True`. In this mode Google sign-in is skipped, a mock user and mock calendar token are used, and invites are not sent. Data is stored in `roster.db` by default. Setup and deployment with Google Cloud OAuth, Cloud Run and Supabase are covered in [HANDOVER.md](HANDOVER.md).

## Roster Format

A roster is a UTF-8 CSV file whose first line is `name,email,department`. Each email address may appear only once, and an upload replaces the entire list, so include every member each time.

```csv
name,email,department
Your Name,you@example.com,Event Director
```

See [data/rosters/README.md](data/rosters/README.md) for the format guide and [data/rosters/roster_template.csv](data/rosters/roster_template.csv) for a template. The other CSV files under `data/rosters/` are made-up test data. The current department list is in [docs/department_definitions.md](docs/department_definitions.md).

## Project Layout

```
main.py                       FastAPI app, routes and middleware
auth.py                       Google OAuth, session user lookup and LOCAL_DEV_MODE bypass
database.py                   Data access, department normalization and token encryption
models.py                     SQLAlchemy models
google_calendar_service.py    Google Calendar API calls for create, update and delete
config.py                     Environment settings
init_db.py                    Alembic migration runner
templates/                    Jinja2 pages (base, index, create_invite, login, error)
migrations/                   Alembic migrations
data/rosters/                 Roster guide, template and test CSV files
docs/                         codebase-map.md and department_definitions.md
.github/workflows/deploy.yml  Cloud Run deploy workflow
Dockerfile                    Python 3.11 container image
requirements.txt              Pinned Python dependencies
alembic.ini                   Alembic configuration
env.example                   Full environment variable template
env.local.example             Local development environment template
HANDOVER.md                   Setup, deployment and troubleshooting guide
README.md                     This file
```

## Documentation

- [HANDOVER.md](HANDOVER.md) covers setup, deployment, day-to-day tasks and troubleshooting.
- [docs/codebase-map.md](docs/codebase-map.md) describes the architecture, modules, conventions and gotchas.
- [docs/department_definitions.md](docs/department_definitions.md) lists the current departments.
- [data/rosters/README.md](data/rosters/README.md) explains the roster format.

## License

Released under the [MIT License](LICENSE).
