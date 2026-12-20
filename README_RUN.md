# Running PayCore

PayCore (earlier called Mehnatana) is a payroll and salary app for many companies with one login. The
database schema is still called `mehnatana` and the live address is unchanged.

`README.md` is the product specification. This file explains how to run the app, connect it to Supabase, deploy it and back it up.

## 1. On your own computer

You need Python 3.12 or newer.

**Windows (PowerShell):**

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # then open .env and set DEBUG=True
python manage.py migrate        # creates the tables and the statutory rates
python manage.py seed_demo      # two demo businesses with staff and a draft November 2026
python manage.py createsuperuser # the one login that opens every company
python manage.py runserver
```

**Linux or macOS:** the same commands, but use `source .venv/bin/activate` and `cp .env.example .env`.

Then open:

- http://127.0.0.1:8000/ and log in with the login made by `createsuperuser`. You land on **All companies**:
  press **Open** on a company to work on it, or **Add a company**. **Change company** at the top goes back.
- The government rate tables (PF/ESI rates, PT and income tax slabs, due dates) are under **All companies →
  Rates and tax tables** (the `/admin/` screens), with the same login.

If `DATABASE_URL` and `POSTGRES_HOST` are empty, the data is kept in a local `db.sqlite3` file.

Run the tests (315 tests, including all README §17 numbers):

```
python manage.py test
```

`python manage.py seed_demo --reset` deletes the two demo businesses and creates them again, and
`python manage.py seed_demo --delete` removes them.

## 2. Connecting to Supabase

The app connects straight to Supabase's PostgreSQL database, so it needs the **database connection string**, not the API keys (anon or service_role).

1. In Supabase, open **Project Settings → Database → Connection string**.
2. Choose **Session pooler** (port 5432) and copy the URI.
3. In `.env`, paste it as `DATABASE_URL`. Put the database password in place of `[YOUR-PASSWORD]` and add `?sslmode=require` at the end:
   ```
   DATABASE_URL=postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require
   POSTGRES_SCHEMA=mehnatana
   ```
   If the password contains `@`, `:`, `/` or `#`, write it URL-encoded: `@` becomes `%40`, `#` becomes `%23`.
4. Create the tables, then the one login:
   ```
   python manage.py migrate
   python manage.py createsuperuser
   ```

**How the tables stay separate from your other tables:**

- Everything goes into its own schema, `mehnatana`, which is created automatically on the first connection.
- Every table name of the app also starts with `mtn_`.
- Nothing is created or changed in `public`, or in any other schema.
- In the Supabase Table Editor, pick the `mehnatana` schema to see the tables.
- **Do not** add `mehnatana` to *API → Exposed schemas*. Keeping it unexposed means the payroll data cannot be read through Supabase's REST API.

**Demo businesses on the live site.** GitHub → Actions → *Demo businesses* → Run workflow, then choose
`create`, `reset` or `delete`. It adds Shri Ram Kirana Stores and Annapurna Sweets with a draft November
2026; they are opened from All companies with the one login (there are no business logins). Only businesses
whose LIN starts with `DEMO-LIN-` are ever reset or deleted, so a real business is never touched.
Delete the demo businesses before real use.

**Deleting a salary month on the live site** (to do it again from the start). GitHub → Actions → *Delete a
salary month* → Run workflow: write the month (`2026-10`), optionally one company code, and run `dry-run`
first; it lists what would go. `delete` then removes that month for every company (or the one named): its
employee lines and payments marked, advance recoveries (the advances are owed again), increments from its
sheet and its uploaded sheets. Employees, advances and settings stay. If a later month is already finalised,
nothing is deleted until that month is reopened. Locally: `python manage.py delete_month 2026-10 --dry-run`.

## 3. One login, many companies

There is one login for the whole portal; it sees every company. (The old separate admin and business logins
were removed; business logins made before were switched off by migration `accounts 0002`.)

1. **All companies → Add a company.** Fill the code (3–6 capital letters), names, address and state, the first
   salary month and the **weekly off days** (six-day week, Monday to Saturday: tick only Sunday). The new company
   opens straight away.
2. Then work as before: Employees → Upload from Excel, Monthly Salary (download the attendance sheet, upload it,
   finalise), Reports. Everything is for the company shown at the top; **Change company** switches.
3. **Switch off** on All companies hides a company without deleting anything; **Switch on** brings it back.

**Working days.** Each company has its own weekly off days (Settings → Payroll rules). The attendance sheet fills
in each person's working days and weekly offs for the month (joiners and leavers get only their days). With
*Salary is divided by → Working days in the month*, absent days are cut at monthly salary ÷ that month's working
days, so February, March and April each use their own count (for a six-day week in 2026: 24, 26 and 26).

**Attendance register** (month page or Reports): employee number, PAN, UAN (PF No.), ESI number and date of joining
from the employee records, with working days, present, leave, weekly offs, LOP and paid days. Print, or Excel after
finalising.

**Salary payments and the annual report.** After finalising a month, *Mark who has been paid* records who was paid
and when. Reports → *Annual salary report* shows, for a financial year (April to March), salary payable, paid to date
and pending per employee, attendance totals, a month-by-month breakdown and the company's consolidated figures; it
downloads as an Excel file with one sheet per view.

**Without the Excel sheet.** On the month page choose *Calculate by days* (days present; the monthly salary in each
profile is paid for those days) or *Calculate by take-home* (enter only each person's in-hand amount). With Settings
→ Payroll rules → *Minimum-wage split* on (the default) and the state's minimum wages entered once on All companies
→ *Minimum wages*, Basic is the minimum wage and the rest is incentive. By take-home, PayCore calculates paid days
from full-month Basic for the person's skill, ESI of 0.75% of each person's ESI wages (rounded up, as the ESIC portal does) and PF on Basic; incentive
makes take-home exactly the amount after deductions. The calculated paid days are not an attendance record and may
be fewer even when the person worked the full month. Figures change as you type.

**Inactive staff.** On a person's page, *Make inactive* leaves them out of the attendance sheet, registers and salary
from a chosen month; *Make active again* brings them back.

**Attendance sheet checks.** Settings → *Attendance sheet checks* switches the optional checks of the monthly sheet on
or off (overtime and paid-leave limits, days present not above working days, weekly offs filled in, minimum wage).

**Forgotten password or locked login** (5 wrong passwords lock it for 15 minutes): wait 15 minutes, or reset it on the
server with `python manage.py changepassword <username>`.

Statutory rates, PT slabs, tax slabs and due dates are under **Rates and tax tables**. When the law changes, add a new row with its "effective from" date; do not edit the old row. Every change is written to the **Audit log**.

## 4. Vercel (live now)

The app runs at **https://mypaycore.vercel.app** (also https://mehnatana.vercel.app; Vercel project `mehnatana`, region Tokyo `hnd1`,
next to the Supabase database in `ap-northeast-1`). If the database ever moves to another region, move
`regions` in `vercel.json` with it.

- **Deploys:** every push to `main` on GitHub deploys to production automatically (`vercel.json`).
- **Database:** every push to `main` also runs the GitHub Actions job *Tests and database*
  (`.github/workflows/database.yml`): all tests on SQLite, then `migrate` on Supabase and, once, the
  one login (`ensure_admin`). It can also be started by hand: GitHub → Actions → Run workflow.
- **GitHub secrets:** `DATABASE_URL`, `DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_PASSWORD`, and for the
  monitoring jobs `SUPABASE_ACCESS_TOKEN`, `SMTP_USER`, `SMTP_PASSWORD`, `REPORT_EMAIL_TO`, `REPORT_EMAIL_CC`, `ALERT_EMAIL_TO` (section 7).
- **Vercel environment variables (Production):** `DEBUG=False`, `SECRET_KEY`, `ALLOWED_HOSTS=.vercel.app`,
  `DATABASE_URL` (Supabase Session pooler), `POSTGRES_SCHEMA=mehnatana`, `CONN_MAX_AGE=0`,
  `FILE_STORAGE=database`, `WHITENOISE_USE_FINDERS=True`, `MAX_UPLOAD_MB=4`, `SUPPORT_PHONE`, `TIME_ZONE`.
  Change them in Vercel → Project → Settings → Environment Variables, then redeploy.
- **Files on Vercel** (logos, uploaded sheets) are kept in the database table `mtn_stored_file`, because Vercel
  has no lasting disk. They are private, like the media folder, and included in database backups.
- **If you change the database password** in Supabase: update `DATABASE_URL` in both Vercel and GitHub secrets.
- **Custom domain:** add it in Vercel → Project → Settings → Domains, then add it to `ALLOWED_HOSTS` and
  `CSRF_TRUSTED_ORIGINS` (for example `https://payroll.example.com`).
- Uploads are limited to 4 MB on Vercel (Vercel accepts up to 4.5 MB per request).

## 5. Server (one small VPS) — the alternative to Vercel

1 vCPU / 2 GB RAM is enough to start. Install Docker first.

1. Copy the project to the server, e.g. `/opt/mehnatana`.
2. Create `.env` from `.env.example` and set:
   - `DEBUG=False`
   - `SECRET_KEY` (a long random string)
   - `ALLOWED_HOSTS=payroll.example.com`
   - `CSRF_TRUSTED_ORIGINS=https://payroll.example.com`
   - `DOMAIN=payroll.example.com`
   - `DATABASE_URL` (Supabase, as in section 2)
   - `SUPPORT_PHONE`
3. Point the domain's DNS at the server, then run:
   ```
   docker compose up -d
   docker compose exec web python manage.py createsuperuser
   ```

What runs:

- `web`: Django under Gunicorn with 3 workers. It runs `migrate` and `collectstatic` every time it starts.
- `caddy`: gets the HTTPS certificate automatically and allows uploads up to 10 MB.
- Uploaded sheets and logos are kept on the `media` volume. Caddy never serves them; the app does, after checking the company.

To use a local PostgreSQL 16 instead of Supabase:

- Leave `DATABASE_URL` empty.
- Set `POSTGRES_HOST=db`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_SSLMODE=disable`.
- Run `docker compose --profile localdb up -d`.

To update the app: copy the new code, then run `docker compose up -d --build`.

## 6. Backups

`scripts/backup.sh` saves:

- the `mehnatana` schema, with `pg_dump --schema=mehnatana`, as `db-<date>.dump`;
- the media folder, as `media-<date>.tar.gz`.

Both go to `/var/backups/mehnatana`, and files older than 30 days are deleted. Run it every night from cron:

```
30 2 * * *  cd /opt/mehnatana && ./scripts/backup.sh >> /var/log/mehnatana-backup.log 2>&1
```

Also copy that folder off the server, for example to object storage with `rclone` (see the end of the script). Supabase's own daily backups cover the whole project, but they do not include the media folder.

Payroll records must be kept for at least 5 years. Keep old monthly dumps somewhere safe before the 30-day cleanup deletes them.

### Restoring

**Check a dump first** by restoring it into an empty test database:

```
docker run --rm -v /var/backups/mehnatana:/b postgres:17 \
  pg_restore --dbname "postgresql://...test-db..." --no-owner /b/db-20261201-0230.dump
```

**Database (replaces the live `mehnatana` schema):** stop the app first with `docker compose stop web`, then:

```
docker run --rm -v /var/backups/mehnatana:/b postgres:17 \
  pg_restore --dbname "$DATABASE_URL" --no-owner --clean --if-exists /b/db-20261201-0230.dump
```

**Uploaded files:**

```
docker compose run --rm --no-deps -v /var/backups/mehnatana:/backup --entrypoint "" web \
  tar xzf /backup/media-20261201-0230.tar.gz -C /app
```

Then start the app again with `docker compose start web`.

## 7. Keeping the database up, and the daily report

Supabase's free plan pauses a project after 7 days without use. Paused, every page fails. Three things stop
that from happening, and a fourth undoes it if it happens anyway. Nothing here copies data out of Supabase.

| What | When | What it does |
|---|---|---|
| GitHub job *Keep the database up* (`keep-up.yml`) | every hour, at :17 | Asks Supabase whether the project is paused and restores it if it is. Runs a query, checks `https://mypaycore.vercel.app/health/`, saves a health reading and measures storage. Emails the owner when something changes. |
| Vercel Cron | every day, 03:00 UTC | Opens `/health/`, so the database is used daily even if GitHub stops. |
| The app itself | on every connection | Retries a failed connection once after half a second. If the database still does not answer, the page says so (status 503); nothing saved is lost. |
| GitHub job *Daily report* (`daily-report.yml`) | every night, 23:00 IST (17:30 UTC) | Emails the day's report (23:00 yesterday to 23:00 today) to the owner and the client, copied to `REPORT_EMAIL_CC`, only if someone changed something. Logins and page views do not count. Demo and test companies (`DEMO-LIN-`, `TEST-LIN-`) are left out. |

GitHub switches off scheduled jobs in public repositories after 60 days without a commit; the hourly job switches
both jobs back on every time it runs.

**GitHub secrets** (Settings → Secrets and variables → Actions):

- `DATABASE_URL`: already there.
- `SUPABASE_ACCESS_TOKEN`: Supabase → Account → Access Tokens. It lets the hourly job restore a paused
  project. If it expires, the owner gets an email "Supabase token no longer works". Make a new token and
  replace the secret.
- `SMTP_USER`, `SMTP_PASSWORD`: the Gmail address and its 16-letter app password (Google Account → Security
  → App passwords). If the Gmail password changes, make a new app password.
- `REPORT_EMAIL_TO`: who gets the daily report, comma-separated (owner and client).
- `REPORT_EMAIL_CC`: who is copied on the daily report, comma-separated. Kept as a secret because the repository
  is public. The test send ("Only to the owner") copies no one.
- `ALERT_EMAIL_TO`: who gets alerts (owner only).

**Daily report on time.** GitHub starts scheduled jobs when it has room, not at the minute written: on
19-12-2026 the 22:00 IST job started at 01:26 IST, and the hourly job ran only every four hours or so. A late
start still reports the right day (until 11 AM the next morning). For the email at 11 PM sharp, start the job
from outside at 23:00 IST, for example with a free cron service (cron-job.org), which calls GitHub's
"run workflow" API: `POST https://api.github.com/repos/<owner>/<repo>/actions/workflows/daily-report.yml/dispatches`
with the body `{"ref":"main"}` and a fine-grained GitHub token that can only run this repository's Actions. Then
remove the `schedule:` lines from `daily-report.yml`, so the report is not sent twice.

**Send a test report:** GitHub → Actions → *Daily report* → Run workflow. Set "Send even if nothing changed" to
`yes` and "Only to the owner" to `yes`. Leave the date empty for today, or give `YYYY-MM-DD`.
On your computer, `python manage.py daily_report --save-html report.html` writes the email to a file and sends
nothing.

**Alerts and what to do.** Each problem sends one email when it starts and one when it ends, never one every hour.

| Email | Meaning | What to do |
|---|---|---|
| Database was paused — restored automatically | Supabase paused it; the job restored it. | Nothing. |
| Database is paused — automatic restore failed | The restore did not finish. | Supabase dashboard → the project → *Restore project*. |
| Database is not answering / Site is not answering | Checks failed this hour. | Look at status.supabase.com and the Vercel dashboard. If both are fine, check `DATABASE_URL`. |
| Supabase token no longer works | The token expired or was deleted. | Make a new token and update the secret. |
| Database storage passed 80% / 90% | The free plan allows 500 MB; at the limit the database becomes read-only. | See where the space goes on the *System health and storage* page; upgrade the plan or clear old data. |

**In the app.** Home starts with a *System overview*: storage left, storage by company, storage by kind of data,
and the last 24 hourly checks. *Full details* opens `/system/` with the 30-day storage line and every company's
size by kind. These pages read what the hourly job saved; they do not measure the database themselves.
The storage figures per company are estimates (each table's size is shared out by the company's share of its rows).
Uploaded files are counted exactly.

The footer names the developer. Change it with `DEVELOPER_NAME`, `DEVELOPER_EMAIL` and `DEVELOPER_PHONE`
(Vercel environment variables).

## 8. Before going live

- Have a Chartered Accountant check README §8 and §9 against your customers' states (see README §21).
- Compare the ESI upload file's columns with the current template on the ESIC portal.
- Add PT slabs in the admin for any state other than Karnataka and Maharashtra.
