# Database always up and daily report — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep the free-plan Supabase database from pausing (and restore it automatically if it does), alert the
owner once per state change, and email a professional daily report at 22:00 IST on days with real work.

**Architecture:** A new Django app `monitoring` holds the `HealthCheck` table, a public `/health/` page, the
`keep_up` and `daily_report` management commands, and their helpers. GitHub Actions runs `keep_up` hourly and
`daily_report` daily; Vercel Cron opens `/health/` daily. The core app gets a retrying PostgreSQL engine and a 503
page for database errors.

**Tech Stack:** Django 5.2, psycopg 3, stdlib `urllib` for the Supabase Management API, matplotlib (report job
only), Gmail SMTP over SSL, GitHub Actions (`actions/cache` for state), Vercel Cron.

**Spec:** `docs/superpowers/specs/2026-12-19-database-uptime-and-daily-report-design.md`

## Global Constraints

- Every new table is in schema `mehnatana` via the existing search_path and is named `mtn_*`.
- The repository and Actions logs are public: no secret, email address or payroll value in code, docs or logs.
- The report and alerts never show values of PAN, Aadhaar, bank account, IFSC, UAN, ESI IP, mobile or password.
- matplotlib is imported only inside the report code path, never at module import of anything Vercel loads.
- Alerts go to `ALERT_EMAIL_TO` (owner); the report to `REPORT_EMAIL_TO` (owner + client).
- Report window: 22:00 IST the day before → 22:00 IST the report day. Cron `30 16 * * *` (UTC).
- Keep-up cron `17 * * * *`; Vercel cron `0 3 * * *` on path `/health/`.
- Storage limit `DB_SIZE_LIMIT_MB` default 500; warnings at 80 % and 90 %.
- Demo/test companies (`lin` starting `DEMO-LIN-` or `TEST-LIN-`) are left out of the report and its trigger.
- Audit entries without a user are shown as "GitHub job".
- Chart colours: data `#257de0`, failure marker `#dc3c3d` with a text label, text `#191919` / `#666666`, white surface.
- All 315 existing tests keep passing (`python manage.py test`).

## Review Focus

1. Database down for several hourly runs → exactly one "not answering" email, one "answering again" email, and the
   missed hours appear as failed readings in the next report (pending readings flushed on recovery). Task 4 test.
2. A day whose only changes are on demo/test companies → no email. Task 6 test.
3. Audit rows whose object was deleted later (employee deleted, month deleted) → sentence still renders. Task 6 test.
4. The 22:00 IST job starting late (after midnight IST) → still reports the intended day (`default_day` uses
   now − 3 h). Task 6 test.
5. A browser with a session cookie while the database is down → 503 page, not 500 (handler500 checks the exception).
   Task 3 test.

---

### Task 1: `monitoring` app, `HealthCheck` table, probes, settings

**Files:**
- Create: `monitoring/__init__.py`, `monitoring/apps.py`, `monitoring/models.py`, `monitoring/probes.py`,
  `monitoring/migrations/0001_initial.py` (makemigrations), `monitoring/tests/__init__.py`,
  `monitoring/tests/test_probes.py`
- Modify: `config/settings.py` (INSTALLED_APPS + new settings), `.env.example`

**Interfaces:**
- Produces: `HealthCheck` (fields: `checked_at` DateTime default now, indexed; `source` github/vercel/web;
  `ok` bool (database answered); `site_ok` bool|null; `db_ms`, `app_ms`, `connections` PositiveInt|null;
  `db_bytes`, `app_bytes` BigInt|null; `event` "" / "restored" / "restore_failed"; `note` ≤200). `db_table =
  "mtn_health_check"`, ordering `-checked_at`.
- Produces: `probes.ping() -> int` (ms, raises `DatabaseError`), `probes.sizes() -> dict | None`
  (`db_bytes`, `app_bytes`, `connections`; None when not PostgreSQL), `probes.largest_tables(limit=5) ->
  list[tuple[str, int]]` ([] when not PostgreSQL; only tables in `settings.DB_SCHEMA`).
- Produces settings: `EMAIL_USE_SSL` (default true when port 465; then TLS defaults false), `EMAIL_TIMEOUT = 30`,
  `REPORT_EMAIL_TO`, `ALERT_EMAIL_TO` (env_list), `SITE_URL` (default `https://mypaycore.vercel.app`),
  `DB_SIZE_LIMIT_MB` (int, 500), `SUPABASE_ACCESS_TOKEN`, `SUPABASE_PROJECT_REF`, `REPORT_FROM_NAME` ("PayCore").

- [ ] Write tests: `ping()` returns an int ≥ 0 on SQLite; `sizes()` is None and `largest_tables()` is [] on SQLite;
  `HealthCheck._meta.db_table == "mtn_health_check"`.
- [ ] Run `python manage.py test monitoring` → fails (no app).
- [ ] Implement; `makemigrations monitoring`.
- [ ] Run `python manage.py test monitoring` → pass. Commit.

### Task 2: `/health/` page and Vercel Cron

**Files:**
- Create: `monitoring/views.py`, `monitoring/urls.py`, `monitoring/tests/test_health.py`
- Modify: `config/urls.py` (include before the catch-all includes), `vercel.json` (`"crons"`)

**Interfaces:**
- Consumes: `probes.ping`, `HealthCheck`.
- Produces: `GET /health/` (name `health`). 200 `{"status": "ok", "db_ms": n}`; 503 `{"status": "down"}`;
  header `Cache-Control: no-store`; only GET/HEAD. Saves a reading only if none of the same source in the last
  10 minutes; source `vercel` when User-Agent starts with `vercel-cron`, nothing saved when it starts with
  `paycore-keep-up` (the hourly job saves its own fuller reading), else `web`. A failure to save never changes
  the answer.

- [ ] Tests: anonymous GET → 200 + JSON; second GET within 10 min → still one `web` row; `vercel-cron/1.0` UA →
  a `vercel` row even right after a `web` row; `paycore-keep-up/1` UA → no row; `ping` patched to raise
  `OperationalError` → 503 `{"status": "down"}`; POST → 405.
- [ ] Run → fail. Implement. Run → pass. Commit.

### Task 3: Retry once on connect, 503 page for database errors

**Files:**
- Create: `core/db_backend/__init__.py`, `core/db_backend/base.py`, `templates/503.html`, `core/test_db_errors.py`
- Modify: `config/settings.py` (`ENGINE: "core.db_backend"` for PostgreSQL), `config/urls.py`
  (`handler500 = "core.views.server_error"`), `core/views.py`

**Interfaces:**
- Produces: `core.db_backend.base.DatabaseWrapper(postgresql.base.DatabaseWrapper)` overriding
  `get_new_connection(conn_params)`: on `self.Database.OperationalError` sleep 0.5 s (module-level `RETRY_DELAY`)
  and try once more.
- Produces: `core.views.server_error(request)`: if `sys.exc_info()[1]` is a `django.db.OperationalError` or
  `InterfaceError` → `HttpResponse(render_to_string("503.html"), status=503)` with `Retry-After: 60`; otherwise
  `django.views.defaults.server_error(request)`. `503.html` is static (no context processors, no DB), same look as
  `500.html`, text: "We can't reach the database right now" / "Nothing you saved has been lost. Please try again
  in a minute."

- [ ] Tests: retry — parent `get_new_connection` patched to raise `psycopg.OperationalError` once then return a
  sentinel → result is the sentinel, called twice; raising twice → raises. Handler — a test urlconf whose view
  raises `OperationalError`, client with `raise_request_exception=False` → 503 and the 503 text; a view raising
  `ValueError` → 500 page.
- [ ] Run → fail. Implement. Run → pass. Commit.

### Task 4: `keep_up` command — Supabase status/restore, checks, state, alerts

**Files:**
- Create: `monitoring/supabase.py`, `monitoring/state.py`, `monitoring/alerts.py`, `monitoring/keepup.py`,
  `monitoring/management/__init__.py`, `monitoring/management/commands/__init__.py`,
  `monitoring/management/commands/keep_up.py`, `monitoring/tests/test_keep_up.py`

**Interfaces:**
- `supabase.project_ref() -> str | None` (`SUPABASE_PROJECT_REF`, else from the `postgres.<ref>` user of the
  database settings). `supabase.project_status(token, ref) -> str`, `supabase.restore(token, ref) -> None`,
  `supabase.wait_until_healthy(token, ref, timeout=900, every=30) -> str`. Errors raise `SupabaseError(status)`.
  Paused = status `INACTIVE`; healthy = `ACTIVE_HEALTHY`.
- `state.KeepUpState` dataclass: `db_up: bool | None`, `site_up: bool | None`, `storage_level: int` (0/80/90),
  `storage_warned_on: str | None`, `token_warned_on: str | None`, `pending: list[dict]`; `load(path)` (missing or
  broken file → fresh state), `save(path)`.
- `alerts.send_alert(subject: str, lines: list[str]) -> bool` → subject `"[PayCore] " + subject`, to
  `ALERT_EMAIL_TO`, text + small HTML; False (and a log line) when no recipients.
- `keepup.site_check(url) -> tuple[bool, int | None]` (GET `<SITE_URL>/health/`, UA `paycore-keep-up/1`, 20 s).
- `keepup.run(state_path: str, now=None) -> dict` (summary). Order: Supabase step (if token) → database ping +
  sizes → site check → reading saved (or queued in `pending` when the database is down; queued ones flushed on the
  next success) → transitions → storage → save state. Never raises for an outage; returns `{"db_up", "site_up",
  "restored", ...}`. The command prints `::error::` lines for down states and writes `$GITHUB_STEP_SUMMARY` if set;
  exit code 0.
- Alert subjects (exact): "Database is not answering", "Database is answering again", "Site is not answering",
  "Site is answering again", "Database was paused — restored automatically", "Database is paused — automatic
  restore failed", "Supabase token no longer works", "Database storage passed 80%", "Database storage passed 90%".
- Missing state + down → alert; missing state + up → no alert.

- [ ] Tests (all with `supabase.*`, `site_check`, `send_alert` patched): healthy → no alert, one `github` reading;
  `INACTIVE` → `restore` called, alert "…restored automatically", reading with `event="restored"`; restore ends
  `RESTORE_FAILED` → alert "…automatic restore failed"; no token → Supabase not called; `SupabaseError(401)` →
  token alert once, second run same day → no second alert; DB down three runs in a row → one "not answering"
  alert, three pending readings, then recovery → one "answering again" alert and three `ok=False` rows saved with
  their original times; site down → "Site is not answering"; `sizes` 410 MB of 500 → "passed 80%", then 460 MB →
  "passed 90%", then 470 MB → nothing.
- [ ] Run → fail. Implement. Run → pass. Commit.

### Task 5: Keep-up workflow

**Files:**
- Create: `.github/workflows/keep-up.yml`

- [ ] Workflow "Keep the database up": `schedule: "17 * * * *"` + `workflow_dispatch`; concurrency `keep-up`;
  `permissions: actions: write, contents: read`; steps: checkout, setup-python 3.12 (pip cache), install
  `requirements.txt`, `actions/cache/restore@v4` (path `.keep-up-state.json`, key `keep-up-state-${{ github.run_id
  }}`, restore-keys `keep-up-state-`), `python manage.py keep_up --state .keep-up-state.json` with env
  `DATABASE_URL`, `POSTGRES_SCHEMA=mehnatana`, `DEBUG=False`, `SECRET_KEY` dummy, `FILE_STORAGE=database`,
  `SUPABASE_ACCESS_TOKEN`, SMTP env (as Task 9), `ALERT_EMAIL_TO`; `actions/cache/save@v4` with `if: always()`;
  then `gh workflow enable keep-up.yml` and `gh workflow enable daily-report.yml` (`continue-on-error: true`,
  `GH_TOKEN: ${{ github.token }}`).
- [ ] Validate YAML parses (`python -c "import yaml…"` or `gh workflow view` after push). Commit.

### Task 6: Report data — window, filter, sentences, health, storage

**Files:**
- Create: `monitoring/sentences.py`, `monitoring/report_data.py`, `monitoring/tests/test_report_data.py`

**Interfaces:**
- `report_data.window(day: date) -> tuple[datetime, datetime]` (aware, 22:00 IST day−1 → 22:00 IST day).
- `report_data.default_day(now: datetime) -> date` = IST date of `now − 3 h`.
- `report_data.build(day: date) -> Report` dataclass: `day, start, end, entries` (real work only), `quiet: bool`,
  `logins: int`, `kpis` (changes, companies, users, uptime_pct | None, avg_db_ms | None, used_bytes | None,
  limit_bytes), `sections: list[Section(company: str, lines: list[str])]`, `timeline: list[Row(time "HH:MM",
  company, user, what)]` (≤200, `more: int`), `changes_by_hour: list[int]` (24, starting at 22:00),
  `health` (checks, failed, uptime_pct, avg_db_ms, max_db_ms, avg_app_ms, restores, points: list[(datetime,
  db_ms | None, ok)]), `storage` (used, limit, left, pct, app_bytes, growth_bytes | None, largest:
  list[(name, bytes)]), `status: "healthy" | "problems"` (problems when any failed check or restore).
- `sentences.describe(entry: AuditLog) -> str` — one rule per action seen in the code (`payroll.upload`,
  `payroll.finalise`, `payroll.reopen`, `payroll.delete_month`, `payroll.payment`, `payroll.payment_undo`,
  `payroll.line_edit`, `payroll.esi_correction`, `employee.*`, `salary.revise`, `advance.*`, `leave.*`,
  `settlement.*`, `letter.*`, `settings.*`, `opening_balance.*`, `minimum_wage.*`, `company.*`, `admin.*`,
  `designation.*`, `department.*`, `password.change`); unknown → readable action name. Uses only codes, names,
  months ("November 2026"), counts, amounts (₹ Indian format) and changed field *names*.
- `sentences.group(lines: list[str]) -> list[str]` — identical sentences become "… (×3)".

- [ ] Tests: `window(date(2026,12,18))` → 2026-12-17 16:30 UTC → 2026-12-18 16:30 UTC; `default_day` at
  2026-12-18 19:05 UTC (00:35 IST on the 19th) → 2026-12-18; only `login` rows → `quiet`; only demo/test company
  rows → `quiet`; `payroll.finalise` for November 2026 → "Finalised salary for November 2026 (7 employees)";
  `advance.create` amount 5000 → contains "₹5,000"; `employee.update` with `changes` holding a PAN and an account
  number → neither value appears in any sentence, the field names do; an audit row whose employee was deleted →
  sentence still renders; `user=None` row → timeline user "GitHub job"; health from three readings (one failed) →
  uptime 66.7 %, failed 1; storage on SQLite → `used_bytes` None and the report still builds.
- [ ] Run → fail. Implement. Run → pass. Commit.

### Task 7: Charts

**Files:**
- Create: `requirements-report.txt` (`matplotlib>=3.9`), `monitoring/charts.py`, `monitoring/tests/test_charts.py`
- Modify: `.github/workflows/database.yml` (test job also installs `requirements-report.txt`)

**Interfaces:**
- `charts.activity_png(changes_by_hour: list[int], start: datetime) -> bytes` — 24 thin bars (4 px rounded tops
  where feasible, 2 px gaps), x labels every 3 h ("22:00", "01:00", …), y integer ticks, no legend (one series).
- `charts.response_png(points, start, end) -> bytes` — 2 px line of `db_ms`, ≥8 px markers, failed checks as red
  `#dc3c3d` markers on the baseline with the label "failed check", x axis 22:00→22:00 IST, y "ms". Empty points →
  a chart with the text "No readings in this period".
- Both: matplotlib `Agg`, 6.0×2.2 in at 200 dpi, white background, recessive grid, imported lazily.

- [ ] Tests: both functions return bytes starting with `b"\x89PNG"`; `response_png([], …)` works.
- [ ] Run → fail. Implement. Render both to files and look at them (step 7 of dataviz). Commit.

### Task 8: Email and `daily_report` command

**Files:**
- Create: `templates/monitoring/daily_report.html`, `templates/monitoring/daily_report.txt`,
  `monitoring/report_email.py`, `monitoring/management/commands/daily_report.py`,
  `monitoring/tests/test_daily_report.py`

**Interfaces:**
- `report_email.compose(report: Report, to: list[str]) -> EmailMultiAlternatives` — subject
  `"PayCore daily report · Fri 18 Dec 2026 · 37 changes · All systems healthy"` (or "Needs attention"); from
  `"<REPORT_FROM_NAME> Reports <EMAIL_HOST_USER>"`; text body; HTML alternative; charts attached inline as
  `image/png` with `Content-ID` `<activity>` and `<health>` (`multipart/related`).
- Command `daily_report [--date YYYY-MM-DD] [--send-even-if-quiet] [--only-to-owner] [--save-html PATH]`:
  quiet and no `--send-even-if-quiet` → prints "No work on <date>; no email." and exits 0; `--only-to-owner` →
  `ALERT_EMAIL_TO`; `--save-html` writes the HTML (images as data URIs) and sends nothing.
- HTML: 640 px table layout, inline styles, header band, status pill with ✓/! icon + label, six KPI tiles, What was
  done, Activity chart, Server health chart + stats row, Storage meter (HTML bar; amber at ≥80 %, red at ≥90 %,
  always with the % in text), Largest tables, Full timeline, footer.

- [ ] Tests (locmem email backend): busy day → one message to both `REPORT_EMAIL_TO` addresses, subject as above,
  two inline PNG parts, HTML contains "What was done"; quiet day → no message; `--send-even-if-quiet` → one;
  `--only-to-owner` → recipients equal `ALERT_EMAIL_TO`; no PAN/account value anywhere in text or HTML.
- [ ] Run → fail. Implement. Run → pass. Render a sample with `--save-html` and look at it. Commit.

### Task 9: Report workflow, secrets, docs

**Files:**
- Create: `.github/workflows/daily-report.yml`
- Modify: `README_RUN.md` (new section), `DECISIONS.md` (new section), `.env.example`

- [ ] Workflow "Daily report": `schedule: "30 16 * * *"` + `workflow_dispatch` inputs `date` (string),
  `send_even_if_quiet` (choice no/yes), `only_to_owner` (choice no/yes); concurrency `daily-report`; installs
  `requirements.txt` and `requirements-report.txt`; env: database (as Task 5) + `EMAIL_HOST=smtp.gmail.com`,
  `EMAIL_PORT=465`, `EMAIL_USE_SSL=True`, `EMAIL_HOST_USER`/`EMAIL_HOST_PASSWORD` from `SMTP_USER`/`SMTP_PASSWORD`,
  `REPORT_EMAIL_TO`, `ALERT_EMAIL_TO`.
- [ ] Set GitHub secrets `SMTP_USER`, `SMTP_PASSWORD`, `REPORT_EMAIL_TO`, `ALERT_EMAIL_TO` with `gh secret set`
  (values never echoed).
- [ ] Docs: what runs when, secrets, how to send a test report, what each alert means and what to do.
- [ ] Full suite `python manage.py test` → all pass. Commit.

### Task 10: Ship and verify live

- [ ] Whole-branch review (superpowers:requesting-code-review), fix findings, full suite again.
- [ ] Merge to `main`, push. Check: *Tests and database* green (migration applied); Vercel deployment status
  success on the commit (`gh api repos/:owner/:repo/commits/<sha>/status`).
- [ ] Run *Keep the database up* by hand → green, summary shows database and site up, Supabase `ACTIVE_HEALTHY`.
- [ ] `curl https://mypaycore.vercel.app/health/` → 200 `{"status": "ok", …}`.
- [ ] Run *Daily report* by hand with `send_even_if_quiet=yes`, `only_to_owner=yes` → green; confirm with the owner
  that the email arrived and looks right.

---

## Added tasks (owner request, 19-12-2026) — run before Task 10

### Task 11: Storage breakdown snapshot

**Files:** Create `monitoring/storage.py`, `monitoring/tests/test_storage.py`; Modify `monitoring/models.py`
(+ migration), `monitoring/keepup.py`.

**Interfaces:**
- `StorageSnapshot(day: DateField unique, measured_at: DateTime, data: JSONField)`, `db_table =
  "mtn_storage_snapshot"`, ordering `-day`.
- `storage.KINDS` — ordered `(key, label)`: files "Uploaded files and logos", salary "Salary months", staff "Staff
  records", money "Advances and settlements", audit "Audit log", settings "Settings and rate tables".
- `storage.kind_of(table: str) -> str` (by the owning model's app/model; unknown → "settings").
- `storage.measure() -> dict | None` (None when not PostgreSQL): `{"db_bytes", "app_bytes", "other_bytes",
  "kinds": [{"key", "label", "bytes"}], "companies": [{"id", "code", "name", "bytes", "files_bytes",
  "by_kind": {key: bytes}}], "shared_bytes"}`.
- `storage.split_by_company(table_bytes: int, raw_by_company: dict) -> dict` — proportional split (pure function).
- `storage.save_snapshot(data, now) -> StorageSnapshot` (update_or_create on IST day).
- keep-up: after a successful database check, `save_snapshot(measure())` (errors logged, never fatal).

- [ ] Tests: `split_by_company(1000, {1: 30, 2: 10, None: 10})` → `{1: 600, 2: 200, None: 200}`; zero raw →
  all zero; `kind_of("mtn_stored_file") == "files"`, `kind_of("mtn_payroll_line")` → "salary",
  `kind_of("mtn_audit_log") == "audit"`; `measure()` is None on SQLite; two `save_snapshot` calls the same IST day
  → one row; keep-up with `storage.measure` patched saves a snapshot.

### Task 12: Home overview strip and the System page

**Files:** Create `monitoring/overview.py`, `templates/monitoring/_overview.html`, `templates/monitoring/system.html`,
`monitoring/tests/test_overview.py`; Modify `monitoring/urls.py`, `monitoring/views.py`,
`templates/reports/dashboard.html` (include at the top), `static/css/site.css` (overview styles).

**Interfaces:**
- `overview.build(company=None) -> dict | None`: latest snapshot + last 24 h of readings → `storage` (used, limit,
  left, pct, level "ok"/"warn"/"full", growth_7d, full_in_days), `companies` (top 5 + other + shared, each with
  pct of PayCore, `is_open`), `kinds` (with pct, colour slot), `health` (status, label, db_ms, last_check,
  hours: 24 × {"label", "state": ok/failed/none}), `restore_on` (bool). None when there is no snapshot yet.
- `GET /system/` (name `system`, `@login_required`): page with the same plus the per-company table and 30-day
  storage line.

- [ ] Tests: Home shows "System overview" when a snapshot exists and not when none; a failing `overview.build`
  does not break Home; `/system/` needs login and lists each company's estimated size; storage level "warn" at
  80 %, "full" at 90 %; 24 hour blocks with a failed reading marked failed.
