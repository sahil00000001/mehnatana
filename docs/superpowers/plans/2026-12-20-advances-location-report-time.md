# Advances fixed, work location, daily report at 11 PM — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An advance is saved once, can be deleted while nothing has been cut, and shows at once in the draft
salary month. The salary sheet shows an "Advance salary" and a "Location" column. The daily report email goes at
11 PM IST with one more address in CC.

**Architecture:** Advances drive the draft month: every change to an advance (give, change cut, delete) sets that
person's advance cut in each draft month to what is due and works the row out again (`payroll.service`). A one-time
form token with a unique column stops double saves. `Employee.work_location` is free text, default "New Delhi",
frozen into each salary line's snapshot.

**Tech Stack:** Django 5, SQLite in tests / Supabase PostgreSQL live, openpyxl, GitHub Actions.

**Spec:** the owner's request of 20-12-2026 (this conversation). Root cause, confirmed by failing tests in
`advances/tests.py`:
1. Giving an advance or changing its monthly cut never touched the draft month. The entry pages keep the advance
   stored on the row, so saving them again kept ₹0. (Also the advance was given with "₹0 a month".)
2. Nothing stopped a second press of Save from creating a second advance.
3. There was no way to delete an advance.
4. Daily report: not a time zone mistake. Cron `30 16 * * *` is 22:00 IST; GitHub created the run at 19:56 UTC
   (01:26 IST), 3 h 26 min late. The hourly keep-up job ran only every ~4 hours on 19–20 December.

## Global Constraints

- Default work location: `New Delhi`. Free text, no drop-down. Existing employees get `New Delhi`.
- Column headings: `Advance salary` and `Location`.
- Report time: 23:00 IST (`30 17 * * *` UTC); window 23:00 the day before → 23:00.
- CC address `mudgilkeshav1@gmail.com` goes in the GitHub secret `REPORT_EMAIL_CC`, never in the repository
  (the repository is public). The test send ("Only to the owner") has no CC.
- Finalised months never change. Money is whole rupees.

## Review Focus

- Advance dated after the draft month (e.g. given 05-12-2026, November open): not cut in November; the message
  says it is cut from December. → Task 1 `test_an_advance_given_after_the_month_is_not_cut_in_it`.
- Advance cut larger than the salary earned: the advance is still saved; the draft row is left as it was, with a
  warning and a link to the row. → Task 1 `test_a_cut_bigger_than_the_salary_leaves_the_row_and_warns`.
- Month worked out by take-home: the cut is applied and take-home stays exactly the amount written.
  → Task 1 `test_take_home_stays_exact_with_the_cut`.
- Two presses at the same moment (race): the unique token makes the second insert fail; it lands on the first
  advance. → Task 2 `test_pressing_save_twice_gives_one_advance`.
- An older employee sheet without the Work Location column keeps the saved location. → Task 4
  `test_old_sheet_without_location_keeps_it`.

---

### Task 1: Draft months follow advance changes

**Files:** Modify `payroll/service.py`, `advances/views.py`. Test `advances/tests.py`.

**Interfaces:** Produces `service.follow_advances(company, employee) -> list[tuple[PayrollRun, PayrollLine | None, Decimal, str | None]]`
(run, line or None, cut due, problem text or None) for each draft month of the company that has a row for the
person, oldest first. Sets `line.advance_deduction` to the cut due (`suggested_advance` of `open_advances(...,
given_by=month_end(run.month))`), works the row out with `compute` + `fill_line`, saves, updates PF admin. A row
whose check fails (`check_row(strict=True)`) is left unchanged and its problem returned.

- [ ] Tests (already written, failing): `test_a_new_advance_is_cut_in_the_draft_month_at_once`,
  `test_a_changed_monthly_cut_follows_in_the_draft_month`, `test_saving_the_by_days_page_again_keeps_the_advance`,
  `test_an_advance_given_after_the_month_is_not_cut_in_it`, plus
  `test_a_cut_bigger_than_the_salary_leaves_the_row_and_warns` (cut 99,000 on a 15,000 advance… use amount
  99000, cut 99000 → row unchanged, warning shown) and `test_take_home_stays_exact_with_the_cut`.
- [ ] Implement `follow_advances`; in `advances/views.py` replace `_hint_for_uploaded_month` with
  `_follow(request, employee)` that calls it and says, per month: "₹X advance will be cut from NAME's salary for
  MONTH." / "No advance is cut in MONTH: it was given after the month." / the problem with a link to the row.
  A ₹0 cut adds: "Nothing will be cut from salary until you set a monthly cut."
- [ ] `DEBUG=True .venv/Scripts/python.exe manage.py test advances payroll` → OK.

### Task 2: An advance is saved once

**Files:** Modify `advances/models.py` (+ migration `0002`), `advances/forms.py`, `advances/views.py`,
`templates/advances/form.html`, `static/js/site.js`.

**Interfaces:** `Advance.submit_token = UUIDField(null=True, blank=True, unique=True, editable=False)`;
`AdvanceForm.submit_token` hidden `UUIDField`, initial `uuid4()` on GET.

- [ ] Test `test_pressing_save_twice_gives_one_advance` (written).
- [ ] View: if an advance of the company already has the token → info "This advance was already saved." and
  redirect to it. Save inside `transaction.atomic()`; on `IntegrityError` do the same.
- [ ] `site.js`: a form with `data-submit-once` ignores a second submit; the flag is cleared on `pageshow`.

### Task 3: Delete an advance

**Files:** `advances/urls.py`, `advances/views.py`, `templates/advances/detail.html`, `monitoring/sentences.py`.

- [ ] Tests (written): delete with nothing cut; delete a duplicate keeps the other cut; refused once a finalised
  month or settlement recovered from it.
- [ ] `advance_delete(request, pk)` (POST only): refused with a message if `adv.recoveries` exist; else delete,
  audit `advance.delete` {employee, amount}, `follow_advances`, redirect to the list. Detail page: a "Delete this
  advance" button with `data-confirm`, only when nothing has been recovered. Sentence: "Deleted an advance of ₹X
  given to NAME".

### Task 4: Work location on the employee

**Files:** `employees/models.py` (+ migration), `employees/forms.py`, `templates/employees/detail.html`,
`excel_io/columns.py`, `excel_io/builders.py`, `employees/importer.py`, `payroll/service.py`
(`employee_snapshot`), `payroll/models.py` (`PayrollLine.work_location` property).

**Interfaces:** `Employee.work_location = CharField(max_length=100, blank=True, default="New Delhi")`;
`PayrollLine.work_location -> str` = snapshot value, else the employee's.

- [ ] Tests in `employees/test_location.py`: new employee defaults to New Delhi; form saves free text; sheet
  column read and written; `test_old_sheet_without_location_keeps_it`; empty cell for a new person → New Delhi,
  for an existing one → kept.

### Task 5: Salary sheet columns

**Files:** `templates/payroll/month.html`, `payroll/views.py` (`export`, `REVIEW_HEADERS`),
`reports/views.py` (`REGISTER_COLUMNS`, `register_xlsx`), `templates/reports/register.html`,
`payroll/amounts.py` (`FIGURES` + "advance"), `templates/payroll/amounts.html`.

- [ ] Tests in `advances/tests.py::SalarySheetColumnsTest`: month page shows "Advance salary" and "Location" with
  the person's values in the default view; register (print and Excel) has both; month Excel has both; entry page
  shows the cut and the preview JSON has `figures["advance"]`.

### Task 6: Daily report at 11 PM with CC

**Files:** `monitoring/report_data.py` (`REPORT_HOUR = 23`, `default_day` = IST date of `now − 12 h`),
`monitoring/report_email.py` (`compose(report, to, images=None, cc=None)`),
`monitoring/management/commands/daily_report.py`, `config/settings.py` (`REPORT_EMAIL_CC = env_list(...)`),
`.github/workflows/daily-report.yml`, `monitoring/charts.py`, `templates/monitoring/*`, tests in
`monitoring/tests/`.

- [ ] Tests: window(18-12) = 17-12 17:30 UTC → 18-12 17:30 UTC; default_day at 23:00 IST → that day, at 10:59 IST
  next day → the day before; compose with cc sets `message.cc`; `--only-to-owner` sends no CC.

### Task 7: Records and the whole suite

- [ ] DECISIONS.md (advances drive drafts, delete rule, location), README_RUN.md (11 PM, `REPORT_EMAIL_CC`, why
  GitHub may start late and how to trigger exactly).
- [ ] `DEBUG=True .venv/Scripts/python.exe manage.py test` → all pass; `makemigrations --check` → no changes.
