# Karyaa Client Onboarding System

Internal Flask web application used by the Karyaa team (a managed remote staffing company in India) to onboard new clients, run discovery calls, generate branded PDF client briefs, and track active clients & assigned staff.

## Run & Operate

- Workflow: `Start application` — runs `python artifacts/karyaa/app.py` on port `8080` (served at `/` via the shared proxy).
- Login password: `karyaa2024`
- Database: SQLite. Default path: `artifacts/karyaa/karyaa.db` (auto-created and seeded with one sample client on first run).
- **Persistent storage on Replit:** set `DATABASE_PATH` (e.g. `/home/runner/karyaa-data/karyaa.db`) in Replit Secrets or `artifact.toml` `[services.env]`. The app creates the parent directory on boot and copies the bundled default DB once if the persistent file does not exist yet. Check server logs for `Using database: ...`.

## Stack

- Python 3.11
- Flask (templates + sessions)
- SQLite (stdlib `sqlite3`)
- ReportLab (branded PDF generation)
- Vanilla HTML / CSS / JS (no React, no build step)
- Google Fonts: Cormorant Garamond (headings), Inter (body)

## Where things live

- `artifacts/karyaa/app.py` — single Flask app: routes, DB schema, PDF generator
- `artifacts/karyaa/templates/` — Jinja2 templates (`_base.html`, `login`, `dashboard`, `client_form`, `client_view`, `client_brief`, `staff`)
- `artifacts/karyaa/static/styles.css` — full brand stylesheet (navy/gold/teal palette)
- `artifacts/karyaa/.replit-artifact/artifact.toml` — service config (port 8080, path `/`)

## Pages

- `/login` — gold-padlock login page (password `karyaa2024`)
- `/` — Dashboard: stat cards, search, clients table with status badges
- `/clients/new`, `/clients/<id>/edit` — Discovery form (Sections A–G) with 60-second auto-save toast
- `/clients/<id>` — Client detail view with status update, notes, and timeline
- `/clients/<id>/brief` — PDF preview page with download / email / print
- `/clients/<id>/brief.pdf` — Generated branded PDF (ReportLab)
- `/staff` — Staff management (add/list/remove)

## Architecture decisions

- Single-file Flask app for simplicity per the spec — all routes, DB init, and PDF generation in `app.py`.
- Multi-select fields (business types, software, tasks, languages) are stored as JSON-encoded text in SQLite for portability.
- Auto-save POSTs to `/clients/<id>/autosave` and silently upgrades the URL to a draft id when starting from a blank form. Autosave does **not** change `is_draft` on existing clients (only explicit Save / Save Draft does).
- Dashboard lists all clients; drafts show a **Draft** badge. Stat cards count non-draft clients only.
- Section G (Karyaa Internal) is visually de-emphasized in the form and omitted from the client-facing PDF.

## User preferences

- Brand palette must be honored exactly: navy `#0D1B2A`, gold `#C8962A`, teal `#1A7A7A`.
- "karyaa" wordmark in Cormorant Garamond + "YOUR TEAM IN INDIA" small caps tagline; no logo image.

## Gotchas

- Do not edit `artifacts/karyaa/.replit-artifact/artifact.toml` directly — write a sibling `artifact.edit.toml` and use `verifyAndReplaceArtifactToml`.
- Schema changes: bump or drop the active DB file (`DATABASE_PATH` or `artifacts/karyaa/karyaa.db`) so `init_db()` migrates/creates tables. Do not commit `karyaa.db` to git (runtime data).

## Pointers

- Spec source: `attached_assets/Pasted-Build-me-a-complete-internal-web-application-called-the_1778396291356.txt`
