# Warehouse Management System — API

Django REST Framework API for the 5×5 warehouse (A1 transfer point + 24 storage locations), with
token authentication, role-based permissions (admin / auditor / technician), load/unload
operations, a shuttle status record and occupancy history.

The UI, the main documentation (`README.md`, `DESIGN.md`, `AI_USAGE.md`) and the Playwright suite
live in the UI repository: **https://github.com/SHIVAM3263/wms-ui**.

## Runtime

| | Version |
|---|---|
| Python | **3.12** (3.10–3.13 supported by Django 5.2; developed and tested on 3.12.3) |
| Django / DRF | 5.2 LTS / 3.16 |
| Database | SQLite locally (`SQLITE_PATH`); PostgreSQL when `DATABASE_URL` is set (hosted) |

## Local setup

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

export SQLITE_PATH=./db.sqlite3            # optional; default ./db.sqlite3
export EVAL_ADMIN_USERNAME=demo_admin       EVAL_ADMIN_PASSWORD='<choose one>'
export EVAL_AUDITOR_USERNAME=demo_auditor   EVAL_AUDITOR_PASSWORD='<choose one>'
export EVAL_TECHNICIAN_USERNAME=demo_technician EVAL_TECHNICIAN_PASSWORD='<choose one>'

python manage.py migrate --noinput          # schema + fixed floor layout + shuttle SH-01
python manage.py seed_demo                  # demo accounts + sample stock/history (idempotent)
python manage.py runserver 127.0.0.1:8000 --noreload
```

`GET /health/` returns `{"status": "ok"}` without authentication once the app and database are up.

Copy `.env.example` for the full list of variables (placeholders only; never commit real values).

### Commands

| Command | What it does |
|---|---|
| `migrate --noinput` | Creates tables, then a data migration creates locations A1–E5 and shuttle `SH-01`. |
| `seed_demo` | Creates **or updates** the three demo accounts from `EVAL_*` variables (sets password, role, reactivates). Missing variables are skipped with a warning. Seeds 19 synthetic pallet records (15 in stock), their movement log and 10 days of sample occupancy history **only if the database has no pallet records**; existing stock and other users are never modified. Safe to re-run. |
| `reset_demo_data --database-file PATH` | **Destructive**, separate on purpose: deletes pallets, movements and history, then re-runs `seed_demo`. Refuses unless the DB is SQLite and `PATH` equals the configured `SQLITE_PATH`. Users are kept. |
| `test` | Runs the API test suite (31 tests: permissions, validation, conflicts, tokens, seeding, history). |

`evaluation.json` runs `python manage.py seed_demo` after migrations and declares `/health/` as the ready path.

### Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `SQLITE_PATH` | `./db.sqlite3` | SQLite file (local/evaluation). Ignored when `DATABASE_URL` is set. |
| `DATABASE_URL` | — | PostgreSQL URL for hosted deployment. |
| `DJANGO_SECRET_KEY` | dev key | **Must** be set in hosted environments. |
| `DJANGO_DEBUG` | `false` | Debug mode. |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Comma-separated. Render's hostname is added automatically. |
| `CORS_ALLOWED_ORIGINS` | `http://127.0.0.1:5173,http://localhost:5173` | UI origins allowed to call the API. |
| `DJANGO_SECURE` | `false` | `true` behind HTTPS: SSL redirect, secure cookies, HSTS. |
| `LOGIN_THROTTLE_RATE` | `30/min` | Login attempts per client IP. `evaluation.json` raises it to `120/min` for the test run. |
| `AUTH_TOKEN_TTL_HOURS` | `12` | Session token lifetime. |
| `EVAL_{ADMIN,AUDITOR,TECHNICIAN}_{USERNAME,PASSWORD}` | — | Demo accounts for `seed_demo`. |

## API overview

All endpoints except login and `/health/` require `Authorization: Token <key>`.
Errors use one shape: `{"detail": str, "code": str, "errors"?: {field: [msg]}}`.

| Method & path | Roles | Notes |
|---|---|---|
| `POST /api/auth/login/` | public (throttled) | `{username, password}` → `{token, user}` |
| `POST /api/auth/logout/` · `GET /api/auth/me/` | any | Logout revokes only the current session token |
| `GET /api/warehouse/` | any | All 25 cells with their pallet, plus summary counts (polled by the UI) |
| `GET /api/pallets/?status=&q=` · `GET /api/pallets/{id}/` | any | In-stock / unloaded pallets, search; detail includes movements |
| `POST /api/operations/load/` | technician, admin | `{pallet_number, barcode, product_name, quantity, location}` → 201 |
| `POST /api/operations/unload/` | technician, admin | `{location, pallet_id}` → 200 |
| `GET /api/shuttle/` | any | Identifier, status, battery, last operation |
| `GET /api/dashboard/` · `GET /api/movements/` | auditor, admin | Stats, 7-day history, per-column, products, movement log |
| `GET/POST /api/users/` · `PATCH /api/users/{id}/` · `POST /api/users/{id}/set-password/` | admin | Create, change role, deactivate/reactivate, reset password |

Status codes: `400` validation, `401` not signed in / expired / deactivated, `403` role, `409`
conflict with current state (occupied location, duplicate pallet, stale unload), `503` shuttle not idle.

## Local vs hosted

| | Local / evaluation | Hosted |
|---|---|---|
| Database | SQLite file at `SQLITE_PATH` | PostgreSQL (Neon free tier) via `DATABASE_URL` |
| Concurrency | `IMMEDIATE` transactions queue concurrent operations for the write lock; partial unique constraints are the backstop | Shuttle row `SELECT … FOR UPDATE` serialises operations, plus the same constraints |
| Server | `runserver` | `gunicorn` (2 workers) on Render free web service, `build.sh` migrates and seeds |
| Login throttle | per process (local-memory cache) | per gunicorn worker (not shared; see DESIGN.md) |
| Cold start | none | Render free services sleep after ~15 min idle; first request can take ~1 min |

The migrations and the 31 API tests were also run against PostgreSQL 16.
