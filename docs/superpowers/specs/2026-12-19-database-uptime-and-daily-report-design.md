# Database always up, and a daily report — design

Date: 19-12-2026. Status: waiting for the owner's approval. Owner set the report time: 10 PM IST.

## Why

PayCore runs on Vercel (Tokyo) with its data in a Supabase PostgreSQL project on the **free plan**. Supabase pauses a
free project after 7 days without use. On 26-11-2026 the GitHub job *Delete a salary month* failed with
`FATAL: (ENOTFOUND) tenant/user postgres.<ref> not found`, 11 days after the last activity (15-11-2026): the project
had been paused. It was restored by hand later.

The owner wants:

1. The database must never go down. Several cron jobs that back each other up ("backup" here means backup *cron
   jobs*, not copies of the data).
2. A daily email report, sent at 10 PM IST to the owner and the client, **only on days when real work was
   done** (anything other than logging in and looking at pages). It says what was done, how much database storage
   is used and left, and shows server health over the day in graphs that are technical but easy to read, in a sleek,
   professional design.
3. The data stays in Supabase only. No copies anywhere else.

## Goals

- Supabase never sees 7 quiet days: two independent schedulers (GitHub Actions every hour, Vercel Cron once a day)
  each make real database activity.
- If the project pauses anyway, it is restored automatically within about an hour, and the owner is told.
- When the database stops answering, the owner gets one email; when it answers again, one more.
- Health readings are saved through the day, so the report can draw them.
- The daily report, as described above.
- When the database cannot be reached, the app shows a calm "try again in a minute" page (HTTP 503) instead of the
  generic error page, and a brief connection blip is retried once before giving up.

## Non-goals

- No backups or copies of the data outside Supabase. The owner declined them. `scripts/backup.sh` is not changed.
- No second (failover) database.
- No email sending from the live app on Vercel. Email is configured only inside the GitHub jobs, so the app's
  "Forgot password" page keeps working as today (phone number, no email link).
- No paid plan.

## Anti-goals (would make it a failure even if it works)

- The report or any log shows a PAN, Aadhaar, bank account, IFSC, UAN, ESI IP number, mobile number or password.
- A secret or an email address ends up in the repository or in a job log. **The repository is public**, and so are
  its Actions logs.
- One problem sends an email every hour (alert storm).
- Monitoring slows down or breaks normal pages.
- The client receives alarming technical alerts: alerts go to the owner only; the client gets only the daily report.

## Constraints

- Vercel Hobby plan: a cron job runs at most once a day, within ±59 minutes of the time set.
- GitHub scheduled workflows can start late at busy times. In a public repository they are switched off after 60
  days without repository activity.
- Gmail SMTP: `smtp.gmail.com`, port 465 (SSL), with an app password. Plenty for a few emails a day.
- Email apps do not run JavaScript and Gmail does not show SVG, so charts are PNG pictures embedded in the email
  (inline, `Content-ID`), with a plain-text version alongside.
- Free plan database limit: 500 MB. The limit cannot be read with SQL, so it is a setting (`DB_SIZE_LIMIT_MB`,
  default 500).
- The test suite runs on SQLite. Size and connection queries are PostgreSQL-only and must return "not available"
  on SQLite instead of failing.
- The schema is `mehnatana` and every table name starts with `mtn_` (DECISIONS.md). New tables follow that rule.

## Approaches considered (for keeping the database up)

| | What | Trade-off |
|---|---|---|
| A | Keep-awake only: GitHub hourly + Vercel daily | Nothing to set up, but a pause would still need a person to press Restore |
| **B (chosen)** | **A, plus automatic restore through the Supabase Management API** | Needs one Supabase access token (it can manage every project in the account), kept only as a GitHub secret |
| C | Supabase Pro ($25/month) | Never pauses; costs money every month |

The owner chose **B** and creates the token (`SUPABASE_ACCESS_TOKEN`) himself.

## Design

All new code goes in a new Django app, **`monitoring`**, so it stays apart from payroll.

### 1. Health page — `GET /health/`

- Public (no login), GET only. Times `SELECT 1` on the database.
- Answers `{"status": "ok", "db_ms": 12}` with 200, or `{"status": "down"}` with 503. Nothing else is shown,
  because it is public.
- Saves a health reading (`HealthCheck`, below) **at most once every 10 minutes**, so visitors cannot flood the
  table. The source is `vercel` when the request comes from Vercel Cron (user agent starts with `vercel-cron`),
  otherwise `web`.
- `vercel.json` gets `"crons": [{"path": "/health/", "schedule": "0 3 * * *"}]` (around 08:30 IST).

### 2. Table `mtn_health_check`

`checked_at`, `source` (github / vercel / web), `ok`, `db_ms`, `app_ms` (the live site's `/health/` time as seen
from GitHub; empty otherwise), `db_bytes` (whole database), `app_bytes` (PayCore's schema), `connections`,
`event` (empty, or `restored` / `restore_failed`), `note`. Rows are kept (a few thousand a year).

### 3. Keep-up job — `.github/workflows/keep-up.yml`, every hour (minute 17)

Runs `python manage.py keep_up`, which:

1. **Supabase status.** If `SUPABASE_ACCESS_TOKEN` is set: `GET https://api.supabase.com/v1/projects/{ref}`. The
   project ref is taken from `SUPABASE_PROJECT_REF` if set, otherwise from the `DATABASE_URL` user name
   (`postgres.<ref>`). If the status says the project is paused/inactive: `POST /v1/projects/{ref}/restore`, then
   check every 30 s for up to 15 minutes until it is healthy. Email the owner "Database was paused — restored
   automatically at HH:MM IST" (or "could not be restored — press Restore in Supabase"). Save a reading with
   `event=restored` / `restore_failed`. No token: this step is skipped with a warning in the log. Token refused
   (401/403): email the owner once a day that the token no longer works.
2. **Database check and reading.** Connect, time `SELECT 1`, read database size, PayCore schema size and open
   connections, time `GET <SITE_URL>/health/`, save one `HealthCheck` row (source `github`). This is the hourly
   database activity that keeps Supabase awake.
3. **Storage warning.** At the free plan's limit Supabase makes the database read-only, which is "down" for a
   payroll app (uploaded files live in the database too). When the database passes **80%** and again **90%** of
   `DB_SIZE_LIMIT_MB`, the owner gets one email for each level, not more than once a day.
4. **Site check.** The live site's `/health/` is a second up/down state next to the database, so a Vercel outage
   or a broken deploy is noticed too.

**Alerts without alert storms** (decided after the builder check): the run **stays green** when the database or
the site is down, so GitHub's own "run failed" emails (sent for every failed scheduled run) do not pile up. The
problem is shown as an `::error::` annotation and in the run summary instead. The last known state (database
up/down, site up/down, last storage level warned, last token warning date) is kept in a small file carried from
run to run with the Actions cache (`actions/cache`, key per run, restored by prefix). A change of state sends
**one** email to the owner: "Database is not answering" / "Database is answering again", "Site is not answering"
/ "Site is answering again". Sending email needs no database. If the state file is missing (first run, cache
evicted), the current state is taken as the starting point and nothing is sent.

Workflow steps after the command:
- **Stay switched on.** `gh api -X PUT …/actions/workflows/<file>/enable` for `keep-up.yml` and
  `daily-report.yml` (permission `actions: write`), so GitHub's 60-day rule does not switch them off. Vercel Cron
  does not depend on GitHub, so the database is still touched daily even if this fails.
- Its own concurrency group (`keep-up`), so it never waits behind the payroll jobs in the `database` group.

### 4. Daily report — `.github/workflows/daily-report.yml`, 22:00 IST (16:30 UTC)

Runs `python manage.py daily_report` for the 24 hours ending at 22:00 IST that day (22:00 the day before to 22:00),
so work done late at night is in the next day's report and nothing is missed. By hand (Run workflow):
`date` (YYYY-MM-DD, empty = today), `send_even_if_quiet` (yes/no), `only_to_owner` (yes/no, for testing without
emailing the client). Installs `requirements-report.txt` (matplotlib) in this job only, so the Vercel app does not
grow.

**When it sends:** at least one `AuditLog` entry that day whose action is not `login`. Otherwise it prints "No work
on <date>; no email" and stops. Page views are not logged, so "logging in and looking around" never counts.

- **Demo and test companies** (LIN starting `DEMO-LIN-` or `TEST-LIN-`, see `core/demo.py`, `core/test_company.py`):
  OWNER TO CONFIRM. Recommended: left out, both from deciding whether to send and from the report, because their
  data is made up.
- **Changes made by GitHub jobs** (no user, e.g. `payroll.delete_month`, `payroll.esi_correction`) count as real
  work and are shown with "GitHub job" as the user, because they change live payroll data.
- The one shared login means the owner's own changes on real companies count like anyone's.

**Who gets it:** `REPORT_EMAIL_TO` (owner and client). Alerts use `ALERT_EMAIL_TO` (owner only). Both are GitHub
secrets.

**Subject:** `PayCore daily report · Fri 18 Dec 2026 · 37 changes · All systems healthy`

**Layout** (640 px wide, table-based HTML with inline styles so Gmail and Outlook show it the same):

```
┌──────────────────────────────────────────────────────────┐
│ PayCore  ·  Daily operations report                      │
│ Friday, 18 December 2026 · 10 PM to 10 PM IST  ● Healthy  │
├──────────────────────────────────────────────────────────┤
│ [ 37 changes ] [ 2 companies ] [ 1 user ] [ 100% uptime ] │
│ [ 14 ms database ] [ 61 MB of 500 MB used ]               │
├──────────────────────────────────────────────────────────┤
│ WHAT WAS DONE                                            │
│ Company A                                                │
│  • Finalised salary for November 2026                    │
│  • Added 3 employees (EMP021, EMP022, EMP023)            │
│  • Gave an advance of ₹5,000 to EMP012                   │
│ Company B                                                │
│  • Changed payroll rules (divisor, weekly offs)          │
├──────────────────────────────────────────────────────────┤
│ ACTIVITY THROUGH THE DAY   [bar chart: changes per hour]  │
├──────────────────────────────────────────────────────────┤
│ SERVER HEALTH   [line chart: database response, ms, with │
│                  failed checks marked]                   │
│ Checks 24 · Failed 0 · Avg 14 ms · Slowest 41 ms ·       │
│ Site 220 ms · Automatic restores 0                       │
├──────────────────────────────────────────────────────────┤
│ DATABASE STORAGE  [bar: used / left of the 500 MB limit] │
│ Used 61.2 MB (12%) · Left 438.8 MB · PayCore 48.0 MB ·   │
│ +0.4 MB since yesterday · Largest tables (top 5)          │
├──────────────────────────────────────────────────────────┤
│ FULL TIMELINE  time · company · user · what (up to 200)  │
├──────────────────────────────────────────────────────────┤
│ Sent automatically by PayCore at 10 PM IST.              │
└──────────────────────────────────────────────────────────┘
```

**"What was done"** is written as plain sentences, one rule per audit action (about 40 kinds: salary upload,
finalise, reopen, delete month, payments, employees, advances, leave, settlements, letters, settings, minimum
wages, companies, admin rate tables, password change). Similar entries are grouped with a count. Unknown actions
fall back to a readable form of the action name.

**Sensitive data:** sentences use only employee codes and names, months, amounts and the names of the fields that
changed, never their values. Fields such as PAN, Aadhaar, bank account, IFSC, UAN, ESI IP, mobile and password
are never shown. A test checks this.

**Charts:** matplotlib (Agg), PNG at 2× size for sharp phones, one accent colour, light grid, every chart has alt
text, built following the `dataviz` skill.

### 5. Database errors in the app

- **One retry on connect.** A small database engine (`core.db_backend`, extending Django's PostgreSQL engine)
  retries a failed new connection once after 0.5 s. A paused or missing database still fails within about a second.
- **503 page.** `handler500` checks the error: a database `OperationalError` / `InterfaceError` renders
  `templates/503.html` ("We can't reach the database right now. Nothing you saved has been lost. Please try again in
  a minute.") with status 503. Other errors keep today's 500 page.

### 6. Settings and secrets

New settings: `EMAIL_USE_SSL` (for port 465), `REPORT_EMAIL_TO`, `ALERT_EMAIL_TO`, `SITE_URL`
(default `https://mypaycore.vercel.app`), `DB_SIZE_LIMIT_MB` (default 500), `SUPABASE_ACCESS_TOKEN`,
`SUPABASE_PROJECT_REF`.

GitHub secrets: `SMTP_USER`, `SMTP_PASSWORD`, `REPORT_EMAIL_TO`, `ALERT_EMAIL_TO` (set by Claude from the details
the owner gave), `SUPABASE_ACCESS_TOKEN` (set by the owner). `DATABASE_URL` already exists. Nothing new is needed
in Vercel.

### 7. Docs

README_RUN.md: a section "Keeping the database up, alerts and the daily report" (what runs when, the secrets, how
to send a test report, what to do if an alert arrives). DECISIONS.md: the decisions above.

### 8. Checks before calling it done

- Tests (SQLite) for: health page (ok, down, throttling, Vercel source), retry engine, 503 page, `keep_up` with a
  faked Supabase API (healthy, paused → restored, restore fails, no token, token refused), `daily_report` (quiet
  day → no email; busy day → one email to both, subject, charts attached, no sensitive values; `only_to_owner`).
- All 315 existing tests still pass.
- Live: run *Keep the database up* by hand and see a green run; run *Daily report* by hand with
  `send_even_if_quiet=yes`, `only_to_owner=yes` and check the email arrives and looks right.

## Left to the builder

Exact wording of each sentence, chart colours and sizes, HTML details, file layout inside `monitoring`.

## Calls made by Claude (owner can change)

- Keep-up runs stay green during an outage; Claude's own one-email-per-change alerts replace GitHub's hourly
  failure emails (builder check).
- Storage warnings at 80% and 90% of the limit, and site up/down alerts, owner only (builder check).
- "Largest tables" lists only PayCore's own tables; `503.html` is a static page that needs no database.
- Changes made by GitHub jobs count as real work.
- Report window: 22:00 IST the day before to 22:00 IST (owner asked for the email at 10 PM IST).
- Alerts go to the owner only; the client gets only the daily report.
- The report shows employee codes and names but never ID or bank numbers.
- The keep-up job runs every hour at minute 17; Vercel Cron at about 08:30 IST.

## Addendum (19-12-2026): overview widgets on Home and a storage breakdown

The owner asked for widgets at the top of Home showing how much database storage is left and server health, with
storage as the main concern: **where** the storage is used, by **which company** and by **what kind of data**,
shown graphically and professionally.

- **Storage snapshot.** The hourly keep-up job measures a breakdown and saves it (`mtn_storage_snapshot`, one row
  per IST day, overwritten each hour, so it grows by one small row a day):
  - totals: whole database, PayCore's schema, and "Supabase and system" (the difference);
  - by kind: uploaded files and logos, salary months, staff records (employees, leave, letters), advances and
    settlements, audit log, settings and rate tables (everything else in the schema);
  - by company: each company's share, estimated table by table from its rows' share of the table
    (`pg_column_size`), plus its files counted exactly from `mtn_stored_file.size` (paths are
    `private/<kind>/<CODE>/…`). Rows with no company (rate tables, logins, sessions, health readings) are
    "Shared". Shown as estimates ("about").
- **Home, top: "System overview", four cards** (pages read only the saved snapshot and the last 24 h of
  readings: two small queries; any error hides the strip and never breaks Home):
  1. Database storage: meter of used / left of the limit, %, growth over the last 7 days, "full in about …" when
     growing. Amber at ≥80 %, red at ≥90 %, always with the words.
  2. Storage by company: horizontal bars, largest first (top 5 + "Other companies" + "Shared"), the open company
     marked "(open now)".
  3. Storage by kind: one stacked bar with a legend and sizes.
  4. Health: status with icon and label, database response, the last 24 hours as hourly blocks (ok / failed /
     no reading, each with its label in the tooltip), time of the last check, whether automatic restore is on.
- **System health & storage page** (`/system/`, login required), opened from the cards: the same, larger, plus a
  table per company (files, salary, staff, audit log, other, total) and storage over the last 30 days.
- Charts on these pages are server-drawn inline SVG/HTML (no JavaScript library), following the `dataviz`
  skill: one hue for magnitude, the fixed categorical order for kinds, status colours only with icon + label,
  native tooltips.
- The daily report's storage section uses the same snapshot (adds "by company" and "by kind").
