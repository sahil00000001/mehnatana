# Decisions taken while building

README §0 rule 6: where the README was unclear, the simplest behaviour that keeps data safe was chosen and written down here. Places where the README disagrees with itself also have a `# NOTE:` comment in the code.

## Database (Supabase)

- **Own schema plus a table prefix.** Every table lives in the PostgreSQL schema `mehnatana` (setting `POSTGRES_SCHEMA`), and every Mehnatana table name starts with `mtn_`. Django's own tables (`django_migrations`, `auth_*`, sessions) live in the same schema, so nothing touches the other tables in the shared Supabase project. The schema is created on the first connection, and every connection sets `search_path` to it (`core/db.py`).
- **Not exposed by the Supabase Data API.** A non-`public` schema is not reachable through Supabase's REST API, so payroll data cannot be read with the project's anon key. Do not add `mehnatana` to "Exposed schemas" in Supabase.
- **No Supabase API keys.** Django talks to PostgreSQL directly, so it needs only the database connection string. Use the **Session pooler** (port 5432): the Transaction pooler (6543) does not keep the per-connection `search_path`. Server-side cursors are switched off so that poolers work.
- **SQLite when no database is configured.** This is for local development and the tests.

## Code structure

- Company screens are function views with `@company_required`. Every single-object fetch goes through `company_get()`, which always adds `company=request.company`. `CompanyScopedMixin` exists for class-based views; plain functions read more simply here.
- `page()` renders every normal screen with its title and one-line instruction.

## Money and the engine

- `payroll/engine.py` is Appendix A unchanged, except that PT slabs and tax slabs arrive through `Rates` (`pt_slabs`, `tax_new`, `tax_old`) from the database. The senior-citizen old-regime slab lists are built from `TaxConfig` instead of being written out by hand, with identical results (NOTE in `engine.py`). Every golden number in §17.1 and §17.2 is tested against both the reference constants and the seeded tables.
- The 50% wage test uses gross pay without employer contributions, per README §8.3. The switch point is `engine.code_wages()`.
- ESI coverage is decided by the structure at the start of the contribution period. An increment entered in the period's first month (April or October) takes effect from the 1st, so it counts for that period too.
- Money entered in sheets and forms must be whole rupees. Paise are refused, not silently rounded.
- The default "name as per UAN" drops dots, so "Mohd. Arif" becomes "MOHD ARIF" as in the golden ECR line (NOTE in `employees/models.py`).
- The PF ceiling of ₹25,000 starts on 17-09-2026, and rates are read on the month's last day. So September 2026 already uses ₹25,000 and shows `RATE_CHANGED_IN_MONTH` (NOTE in the statutory seed).
- `DueDate` has two extra optional fields (`march_due_day`, `march_due_month`) for "TDS for March by 30 April", plus `applies_to_state` for state PT reminders.

## Salary months

- **Uploads in order.** A month can be uploaded only after every earlier month is finalised, because TDS depends on the finalised year-to-date. Its sheet can be downloaded at any time.
- **Rechecked at finalise.** Finalising recalculates every line and checks again that each advance deduction is within what is still outstanding.
- **Settings changes update drafts.** Changing payroll rules or opening balances recalculates the draft months. Finalised months never change.
- **Re-upload clears stale rows.** Re-uploading a draft removes draft rows for people no longer paid that month, for example after their joining date was corrected.
- **Relieve and Undo relieve.** Undo relieve is refused if any month after the leaving month is finalised. Relieve is refused if the person was paid in a finalised month after the chosen last working day.
- **Revise salary from open months only.** Revise salary offers months from the first open month onwards, never a finalised month.
- **Month documents and files** (§7) are made only for finalised months; draft months redirect with a message. Print previews of drafts carry a "DRAFT — not final" watermark.

## Excel

- **Our sample files only.** A file without our hidden `_meta` sheet is refused, with a message to use our sample or pre-filled sheet. Wrong template type, company or month is explained in words.
- **Failed uploads are kept privately** (`media/private/uploads/<CODE>/failed/`), and the session remembers the mistakes. That is what "Download my sheet with mistakes marked" uses.
- **Monthly sample file.** The URL map has no route for the monthly sample, so it is served as `sheet.xlsx?sample=1`.
- **Opening-balances sheet** has an extra grey "Employee Name" column after Emp Code, for reading only.
- **Employee upload details:**
  - An empty Payment Mode means Bank if an account number is given, otherwise Cash.
  - For existing employees, empty Yes/No or drop-down cells keep the saved value.
  - An empty Aadhaar cell keeps the saved number, and the export never writes Aadhaar out.
- **ID columns** (UAN, IP, account, mobile, PAN, IFSC) are Excel Text cells, so long numbers and leading zeros survive.
- **Dates** are DD-MM-YYYY (or a real Excel date or ISO). The US month/day order and 2-digit years are never accepted. The same applies in forms, so `05/11/2026` means 5 November.

## Making it easy for the owner (added after testing)

- **Salary in the employee sheet.** When an uploaded employee list has a different salary (Basic, DA, HRA, Conveyance, Other) for someone already in the app, nothing is ignored silently. The app shows one page listing each change (now → in your file) with a "New salary from" month and two buttons: "Yes, save and change these salaries" or "Save, but keep the old salaries". The old salary stays in the history, and finalised months are never offered. An empty Basic cell means "no salary given" and is not a change.
- **Draft months follow changes at once.** Revise salary, editing or relieving an employee, an employee upload, payroll rules and opening balances all recalculate the draft months straight away. Finalised months never change.
- **Designation and Department are type-in boxes with suggestions.** A new name is created on save, so a brand-new shop can add its first employee without visiting Settings. Names are matched ignoring capitals.
- **"Save and add another"** on the Add employee form.
- **No duplicate numbers.** The same UAN, PAN, ESIC IP number or Aadhaar on two people is refused, in the form and in the upload.
- **Monthly sheet with empty days.** A completely unfilled sheet is refused with one message ("No days are filled in this sheet"). A single row with all day columns empty is refused for that row. Before this change, both would have paid ₹0.
- **Headings are matched forgivingly**, ignoring capitals, spaces, ₹, "*", "(optional)" and punctuation. A column we do not know, which has something written in it, is refused with a clear message, because silently ignoring it could lose data (for example a hand-renamed "Increment" column). An empty extra column is fine.
- **A new shop's Home page** says "Start here: add your employees". Uploading a month with no one to pay explains what to do instead.

## Payslip designs

- **Three designs, chosen per company** under Settings → Payslip design: *Classic ledger* (the README §11.1 Form V layout), *Modern* (shaded header, details grid, monthly rate next to each earning, large net pay box) and *Simple, with receipt* (one table plus a signature/thumb-impression receipt strip for cash pay). The platform admin can also set the design when creating the company.
- **Same particulars in every design.** All three print every Form V particular; only the layout differs. Modern and Simple leave out earnings and deductions that are zero; Classic shows every row, like a register.
- **Previews.** The settings page shows each design with the company's latest payslip, or a sample employee before the first month.
- **Options on the same page:** show or hide what the employer also paid (PF, EDLI, PF admin, ESI); two payslips per A4 sheet (moved here from Payroll rules); an optional note printed at the bottom.

## Safety checks added after testing

- **Amount limits.** Every amount box accepts its own displayed value (12000, 12000.00, 12,000 or ₹12000). Any single amount above ₹99,99,999, and more than 300 overtime hours in a month, is refused as a typing mistake; larger values would not fit the database columns.
- **Notes for doubtful values** (shown, not blocking): more than 100 OT hours; a TDS override above 30% of the salary; weekly offs left empty so those days became LOP.
- **What the owner confirms is what gets locked.** The Finalise page works the month out again before showing the totals. Finalising is refused while someone who should be paid that month is missing from the sheet, and for a month that has not started yet.
- **Finalised months are not contradicted.** A date of joining cannot move after a month the person was already paid for. A last working day cannot fall before the days a finalised month paid for. New staff whose joining month is already finalised are told they will be paid from the next open month.
- **Advances.** Only advances given by the end of a month are recovered in it, and an advance cannot be dated in the future.
- **Leavers' TDS.** For someone who leaves in the month, TDS is worked out on actual pay and settled in that month, instead of projecting salary until March (NOTE in `payroll/engine.py`). The README's numbers are unchanged.
- **People serving notice.** Someone with a future last working day still counts as working: they appear in the Active list as "Leaving on …" and can be given an advance.
- **Careful sheet reading:**
  - The monthly sheet must keep all of its columns, because a deleted column would silently become 0.
  - In the employee list, a missing column keeps the saved values, and rows that changed nothing are reported as "already up to date".
  - Emp codes are matched ignoring capitals and spaces.
  - A row with data but no Emp Code is pointed out.
  - Mobile numbers may be written with +91 or a leading 0.
- **Excel downloads never contain live formulas.** Text that starts with "=" (in a name, a note and so on) is written as plain text.
- **Logos are saved as .png or .jpg** according to the file's real content, not its name.
- **Statutory table changes in the admin** are applied to every company's draft months at once. Admin edits and bulk deletes are audit-logged.
- **Error pages.** A friendly page is shown for server errors and for an expired form (CSRF).

## Logins and admin

- **One login, many companies** (changed after the fourth review). The separate platform-admin and business-owner
  logins were replaced by one login that sees every company. The company being worked on is chosen on **All
  companies** and kept in the session (`core.tenancy.SESSION_COMPANY`); `TenantMiddleware` turns it into
  `request.company`, so every existing screen and every `company_get()` check works unchanged. A screen opened with
  no company chosen goes to All companies and comes back after **Open** (`?next=`, checked to be on this site).
- **Old business logins** are switched off (not deleted) by migration `accounts 0002`, so the audit log keeps their
  names. `User.company` and `User.role` were removed.
- **Companies are added and switched off on the main site**, not in the admin. Switching off keeps every record and
  closes the company if it was open.
- **The admin screens** keep only the statutory tables and the read-only audit log, behind the same login: `/admin/login/`
  redirects to the one login page. Companies, logins and groups are not registered there.
- **Lockout everywhere.** The 5-wrong-passwords lockout sits in the authentication backend.
- **Password-reset email** is offered only when `EMAIL_HOST` is set. Otherwise the page gives the help phone number.

## Working days, attendance register and annual report

- **Weekly off days per company** (`Company.weekly_off_days`, digits Monday = 0 … Sunday = 6; default Sunday = a
  six-day week). At least one working day is required.
- **Salary per working day** is a new choice of divisor (`WORKING`): absent days are cut at monthly salary ÷ (days in
  the month − weekly offs), so each month has its own count. Days before joining or after leaving count only their
  working days, whether or not the Sundays before joining were written as weekly offs. Existing companies keep their
  divisor; a new company starts with working days. Engine version 1.1.
- **The attendance sheet** fills in date of joining, PAN, UAN, ESI number and working days (grey, never read back, so
  older sheets without them still upload) and pre-fills *Weekly Off + Holidays* with the weekly offs while employed.
  Days present are never guessed. A row with only weekly offs is still "empty", so an untouched sheet is refused.
- **Each salary line stores the month's working days** (`PayrollLine.working_days`); older lines were filled with
  days minus Sundays by the migration.
- **Attendance register** reads PAN, UAN, ESI and date of joining from the employee record (falling back to the
  month's snapshot), so details added later appear without re-uploading. Excel only after finalising, like the
  salary register.
- **Salary payments** (`PayrollLine.paid_amount`, `paid_on`) can be marked only on finalised months and never change
  the salary. Pending = net pay − paid.
- **Annual salary report** covers April–March and includes draft months (marked), because their salary is payable
  too. "TSI number" in the request was read as the UAN (PF number); ESI is shown separately.

## Name

- The product is called **PayCore** (`APP_NAME`). The database schema `mehnatana`, the `mtn_` table prefix, the
  repository and the live address are unchanged, so nothing had to be moved.
- **Language.** Only English is listed in `LANGUAGES`, and `LocaleMiddleware` is not on yet. Otherwise the Django admin would switch to Hindi from the browser language before our own strings are translated. All UI strings are wrapped in gettext and ready for Hindi.

## Staff brought over from an older payroll system

- Old payroll records often have no date of birth or father's / spouse's name. Such people can still be
  saved: both fields may be empty **in the database only**. The add / edit form and the Excel upload still
  ask for both, so a person is completed the next time they are edited.
- "Things to fix" lists active staff missing either one, and the employee page says "Not given yet".
- Payroll without a date of birth: EPS follows the person's "pension (EPS) member" tick (the age-58 stop
  cannot be checked), and income tax uses the normal (under 60) slabs. The turning-58 list skips them.
- The one-off import of the old data is not part of this repository: it holds clients' private details.

## Minimum-wage split: by days present or by take-home (14-11-2026)

- `Company.amount_paid_mode` = GROSS ("minimum-wage split" on, default; the code value is historical) or OFF.
  Each month is worked out one of two ways, chosen on the month page. They never mix: each page writes every line
  of the month, and a line's `take_home` decides how it is worked out (empty = by days).
- **By days present** (page "By days present", or the attendance sheet): the monthly salary in the profile (one
  amount, kept in Basic of the salary structure, plus a raise written for the month) is paid for the paid days.
  Basic = the minimum wage for the person's skill (`MinimumWage.in_force`, state of the company) for those days;
  the rest is incentive. The pay is always the profile salary for the days: the minimum wage never raises it.
  A profile salary below the minimum wage is paid as it is, all as Basic, with the note SALARY_BELOW_MINIMUM_WAGE
  (and refused only if the company switches on the sheet check "Stop when the pay is below the minimum wage").
  Decided by the owner on 14-11-2026: attendance pay follows the salary each person is actually paid. Until then
  Basic was raised to the minimum wage. ESI (0.75%) and PF are on Basic (Labour Code wages: the 50% rule applies).
- **By take-home** (page "By take-home"): the owner enters one amount per person: the net pay to be received.
  Basic is the full month's minimum wage for the person's skill, prorated by whole calendar days. PayCore chooses
  the greatest paid-day count for which Basic less employee ESI and PF is within the amount; employee ESI is 0.75% of
  the person's ESI wages, rounded up, as the ESIC portal works it out (a fixed ₹158 until 15-11-2026, which is right
  only for ₹21,000 of wages and made the payslips show more ESI than ESIC charges), and PF is calculated on Basic. Incentive is adjusted so net pay equals the amount
  after payroll deductions. The days are a calculation from the take-home amount, not an attendance record; they
  may be lower even when the person worked the full month. Legacy `Company.take_home_basic` and
  `Company.take_home_esi` values are ignored. The page starts from last month's amount.
- October 2026 default minimum wages are seeded for all 36 states and union territories: Unskilled ₹20,358,
  Semi-skilled ₹22,568, Skilled ₹22,411, and Highly skilled unset. Rates are shared by all companies in each state
  and can be changed on All companies → Minimum wages.
- This method intentionally writes the calculated paid days to the payslip and salary register. Use "By days
  present" or the attendance sheet when the recorded attendance must determine paid days.
- Both pages work the figures out again as you type (`payroll:preview`, JSON, nothing saved; `static/js/entry.js`
  counts the changed figures up or down and makes them glow). The server does the arithmetic, so the preview is
  what Save stores.
- History of the rule on 13-14 November: (1) typed amount matched as take-home or gross, (2) one fixed gross cut
  for absent days, (3) gross paid exactly, (4) take-home = the listed amount. (5) The two entry methods, with
  fixed ESI by take-home. (6) Days on take-home are again derived from the amount; see the current rule above.
- **Minimum wages** are entered per state and month (All companies → Minimum wages), not shipped with the app.
  Saving them works out every company's drafts in that state again.
- With OFF, when minimum wages are entered, a line whose Basic + DA + other allowance is below the minimum for the
  days paid gets a note (and the optional check can stop the upload). The by-days page still works (salary heads).

## ESI as the ESIC portal works it out (15-11-2026)

Checked against the ESIC portal for October 2026 (R R Tempo Service: wages ₹1,01,131, portal employee ₹760,
employer ₹3,287).

- **Employee ESI** is 0.75% of each person's ESI wages, rounded up to the rupee, for every method, take-home too
  (it was a fixed ₹158 there, ₹504 more than ESIC charged that month).
- **Employer ESI for the challan** is 3.25% of the month's total ESI wages, rounded up once (the portal's way). Each
  person's employer share on payslips and cost reports stays rounded up on its own, so those can add up to a few
  rupees more; the ESI statement says so when it happens.
- **ESI upload file** follows the portal's template rules: every cell is text (no commas); days are whole numbers,
  part days rounded up; IP names keep only letters and spaces; 0 days gives reason 1, or for someone who has left
  the leaving reason (2 left service, 3 retired, 5 expired) and the last working day dd/mm/yyyy; someone who left
  after being paid some days is listed that month with reason 0 and no date, and the next month with 0 days, the
  reason and the last working day. The file is .xlsx; the portal asks for .xls (save it as Excel 97-2003, or copy
  the rows into the portal's own template). Writing .xls directly needs a new package (xlwt), not added.

## Date of leaving, leave records, attendance history, full and final settlement (15-11-2026)

Asked for by the owner for every company and every employee.

- **Date of leaving.** Every employee page has a Date of leaving box, separate from Active / Inactive. It sets or
  changes the last working day (the old "Relieve employee"). The same rules apply on the page and in the employee
  Excel list (new optional columns Date of Leaving and Reason for Leaving; an empty cell keeps the saved date):
  never before joining; never against a finalised month (a date before the days already paid, or moving a date
  later across a finalised month the person was left out of); never after a settled full and final settlement.
- **Leave year** is January to December. Leave **taken** is the Paid leave column of finalised months; leave
  **earned** follows Settings → Leave rules: 1 day for every 20 days present (Labour Code, the default), a fixed
  number of days a year (earned month by month for the days employed), or no balances. Leave is counted in half
  days, rounded down. At most 30 days (the Labour Code limit; can be changed or emptied) are carried to the next
  year; the rest lapses. Only finalised months count. Balances from before PayCore and corrections are stored as
  leave entries; nothing else is stored.
- **Attendance reports** read the stored salary months only: any range of months, everyone or one person, staff
  working now, who left, or everyone. Draft months are marked, and so are take-home months (their paid days are
  calculated from the amount, not attendance). Absent = LOP (days not paid).
- **Full and final settlement.** One per person. PayCore fills in: salary of finalised months not marked paid;
  gratuity (Code on Social Security: 15 days' wages ÷ 26 per year of service, a last part year counted if more
  than six months; due after 5 years, after 1 year for fixed-term, and on death without the 5 years; capped at
  ₹20,00,000; wages = Basic + DA + other allowance, at least half the monthly salary, and with the minimum-wage
  split Basic is the minimum wage); leave encashment (leave balance × (Basic + DA) ÷ 26); outstanding advances.
  Every amount can be changed; bonus, overtime, reimbursements, notice pay and others are typed in. A month still
  in draft for the person stops settling. Settling marks those salary months paid, recovers the advances and takes
  the leave paid out off the balance; reopening takes it all back. While settled, the months whose salary it paid
  cannot be reopened or deleted and the date of leaving cannot change. The statement prints with a receipt for the
  person to sign; the signed scan (PDF/JPG/PNG, 4 MB) is kept with it.
- Home shows a notice for anyone who left in the last 60 days without a settled settlement.

## Inactive staff (14-11-2026)

- `Employee.Status.INACTIVE` with `inactive_from` (the 1st of a month not finalised yet): left out of
  `employees_for_month` (attendance sheet, entry pages, registers, salary) from that month on. Not the same as
  relieving: no last working day, no letters. Draft months drop their lines when worked out again; making the
  person active again brings them back into every month not finalised (a started draft then asks for their days).

## Notice board switched off (13-11-2026)

- At the owner's request the notice board is hidden everywhere (Home, the yellow strip, the count in the menu and
  the column on All companies). `SHOW_NOTICES=True` in the environment brings it all back; the code and its tests
  stay.

## Attendance sheet checks (added 13-11-2026)

- Settings → Attendance sheet checks (`Company.sheet_checks`, catalogue in `payroll/checks.py`). Switchable:
  days filled in every row, other-deduction reason, overtime limit (number); extra (off by default): days present
  ≤ working days, weekly offs filled in, paid-leave limit (number), pay not below the minimum wage.
- They apply only when figures are entered (upload, Change one person, Amounts paid), never when a saved draft
  is worked out again, so changing a setting can never break a month already entered.
- Checks that keep the salary arithmetic right (everyone once, days fit the month and employment, no negatives,
  deductions not above pay, a completely empty sheet) are always on and are listed on the page.

## Simpler screens (13-11-2026)

- Menu cut to All companies · Home · Employees · Monthly Salary · Reports · Settings · Help. Notices open from
  Home (the count shows on Home); Advances and Letters are buttons on Employees and on each employee's page.
- Month page: steps already done fold away; the salary table shows Paid days, Gross, Deductions, Net pay and
  Notes, with "Show all columns" for the PF / ESI / tax / employer breakdown. Payroll rules and Change one
  person keep the rarely used settings under "More".

## Two tabs, two companies

- The open company is kept per login session. `{% csrf_token %}` (overridden as a template built-in,
  `core/templatetags/company_csrf.py`) also writes the company the page was shown for, and the middleware refuses
  a POST for a different company ("Nothing was saved. That page was for …"). All companies, login and help pages
  are not checked.

## Settings

- **Company code** is set by the platform admin. Owners cannot change it, because it is part of letter numbers and file names.
- **"First salary month"** is locked after the first upload.
- **New-company defaults:** PF, PT and TDS on; ESI off, since it applies only to 10+ persons in notified areas.
- **Logos** are checked by their first bytes (PNG/JPG) and size (≤ 500 KB). No image library is needed.

## Reports

- **ECR file.** It lists PF members with PF wages, plus zero-pay members while PF is on. Members without a valid 12-digit UAN are left out and listed on the PF statement page, next to the ECR link.
- **ESI file.** Dates are written DD/MM/YYYY. Reason code 2 plus the last working day if the person left that month; 1 if zero days; otherwise 0. **Before going live, compare the columns with the template on the ESIC portal.**
- **"Advance balance after this month"** on the payslip = advances given up to month end, minus recoveries up to and including that month. On a draft it also subtracts this month's deduction.
- **Cash payment list** includes cheque-paid staff, marked "(Cheque)", because they also sign for payment.
- **Notices** replace the dashboard reminders (see "Notices" below).
- **Draft months.** PF, ESI and PT statements of a draft month can be seen and printed (marked draft) but not downloaded as Excel, the same rule as the register and bank sheet. The cost report uses finalised months only; asking for a draft month opens the latest finalised month with a note.
- **Shops without PF or ESI** do not see buttons, Home figures or payslip lines for the scheme they do not have. "Employer also paid" on a payslip lists only the parts that are not zero.
- **TDS report.** The totals row includes the opening TDS, so "Incl. opening" adds up on the page.
- **PT statement.** Slab-wise totals are grouped by the PT amount per person.
- **Register page numbers** ("Page x of y") use CSS page counters. Recent Chrome prints them; other browsers may leave the number off.

## Letters

- **Default texts** are copied exactly from README §12.3–§12.5.
- **"Change the text for this letter only".** The box is pre-filled with every placeholder already filled in except `letter.ref_no` and `letter.particulars_table`. On save the text is rendered again and HTML-escaped.
- **Particulars table placement.** The appointment particulars table cannot be removed. If its placeholder is deleted, the table goes after the paragraph with "following terms". If there is none, it goes before the first numbered term, otherwise at the end.
- **Empty line placeholders.** A line holding only `letter.probation_line` or `letter.resignation_line` disappears when that value is empty.
- **Stored copies include the letterhead**, so a reprint matches the original even after the address changes.
- **Reference numbers** are given while the company row is locked; the unique constraint is a backstop.
- **Pronouns.** Gender "Other" uses they/their/them.
- **Particulars row 13 (ESI: Yes/No)** uses the rates for the month of the letter date.
- **Mistyped placeholders** like `{{ Emp.Name }}` also produce a warning.
- **Save pressed twice.** Within 10 minutes, a letter for the same person, type and date with exactly the same printed text is not saved again (checked while the company row is locked). A corrected text is a new letter with the next number.
- **Resignation date** is kept only when the leaving reason is Resigned, and must be on or before the last working day. The relieving letter mentions the resignation letter only in that case.
- **Relieving and experience letters dated before the last working day** show a warning on the preview, with a link to use the last working day.
- **"Reset to original text"** asks once more before it replaces the company's wording.

## Notices

- **What they are.** The Notices page (and the strip at the top of every page) lists PF, ESI, PT, TDS and salary due dates with "due in N days" or "N days late", months not finalised after they end, staff leaving in the next 14 days, probation ending in the next 30 days, and the "things to fix" list.
- **Urgent** means due within 3 days or late; **soon** means within 10 days. Only these show in the strip and the menu count.
- **Paid or not.** The app does not know whether a due has been paid. A due disappears after its date once the month is finalised, and anything more than 45 days late is dropped.
- **In the app only.** Notices are not sent by SMS, WhatsApp or e-mail.
- **Never break a page.** If working out the notices fails, the error is logged and the page shows without them.

## Uploads (added after the third test round)

- **One answer per file.** The "salary changes" confirm page carries a token for its own file. If another file was uploaded meanwhile (another tab), the answer is refused and nothing is saved.
- **New salary month.** A salary change from the upload never starts before the joining month or before a salary already set for a later month; it starts from that later month instead, and the confirm page says so.
- **Stored files are deleted** as soon as they are not needed: a waiting file when it is answered, replaced or cancelled, and a failed file when it is replaced or the upload succeeds. They hold PAN and bank numbers.
- **Advances added after a sheet is uploaded.** The uploaded sheet keeps what was typed in it. After a new advance or a changed monthly cut, the app says which month is affected and links to that row.

## Vercel deployment

- **Region.** The app runs on Vercel in the Tokyo region (`hnd1`), next to the Supabase database in
  `ap-northeast-1`. A page makes many small database calls, so the app must sit next to the database;
  the one trip from the browser to Tokyo costs far less. (Until 12-11-2026 both were in Mumbai.)
- **Database connections** go through the Supabase **Session pooler**, which works over IPv4. The direct `db.…` host is IPv6-only. Each request opens and closes its own connection (`CONN_MAX_AGE=0`), so serverless instances never hold pooler slots.
- **Files.** Vercel has no lasting disk, so uploaded files are kept in the database (`FILE_STORAGE=database`, table `mtn_stored_file`). Static files are served by WhiteNoise straight from the app folders (`WHITENOISE_USE_FINDERS`), with no collectstatic step.
- **Upload limit.** Vercel accepts requests up to 4.5 MB, so the upload limit there is 4 MB (`MAX_UPLOAD_MB`).
- **Migrations** run in GitHub Actions after the tests pass, never on Vercel itself. Database credentials live only in GitHub secrets and Vercel environment variables, never in the repository.
- **The one login** is created once from secrets (`ensure_admin`) and is never changed by later deployments.

## Keeping the database up, and the daily report (19-12-2026)

- **Why.** On 26-11-2026 every page failed with "tenant/user postgres.… not found": Supabase's free plan had paused
  the project after 7 days without use. The owner asked that the database never go down. They also asked that no
  copies of the data be made outside Supabase.
- **Layers, not one job.** An hourly GitHub job, a daily Vercel Cron call to `/health/`, and a one-time retry on
  every new connection (`core/db_backend`). Any one of them is enough to keep the project from pausing.
- **Automatic restore.** The hourly job asks the Supabase Management API for the project's status and calls
  `/restore` when it is `INACTIVE`, then waits up to 15 minutes for `ACTIVE_HEALTHY`. The access token lives only in
  GitHub secrets.
- **Quiet runs.** The hourly run stays green during an outage, so GitHub does not email every hour. The owner gets
  one email when a problem starts and one when it ends. The last state is kept between runs in the Actions cache.
- **Readings during an outage** are queued in that state and saved once the database answers again, so the
  report's health chart has no gaps.
- **Database speed is measured by the app** (`/health/` reports `db_ms`), not from GitHub's runners in the US,
  whose times are mostly the trip to Tokyo.
- **Storage warnings** at 80% and 90% of the 500 MB limit, sent again only after the figure has dropped 2 points
  below the line and crossed it again.
- **The report** counts only changes recorded in the Audit log. Logins and page views are not changes. Demo and
  test companies are left out. The report describes what changed with codes, names, months and amounts. It never
  includes PAN, Aadhaar, bank, UAN, ESI, mobile or password values. Charts are PNG images inside the email
  (matplotlib, installed only for the report job), because email apps do not run scripts or SVG.
- **Storage per company** is an estimate. Each table's size is shared out by each company's share of the row
  bytes (`pg_column_size`). Uploaded files are counted exactly from `mtn_stored_file`. The pages read a
  snapshot the hourly job saves, so Home never runs size queries.
- **Developer credit** in the footer and the report, at the owner's request.

## Security and deployment

- Two `check --deploy` warnings are silenced on purpose. Caddy already redirects HTTP to HTTPS (W008), and HSTS preload is the domain owner's choice (W021).
- Static files use WhiteNoise without a manifest, so the app (and the tests) run with `DEBUG=False` before `collectstatic`.
- Docker Compose runs `web` and `caddy` against Supabase. A local `postgres:16` `db` service is available with `--profile localdb`.
- Backups dump only the `mehnatana` schema (`pg_dump --schema`) plus the media folder (`scripts/backup.sh`).

## Known limitations

- **Formula cells.** A sheet whose formula cells were never calculated (made by a program, not saved by Excel) is read as if those cells were empty. Files saved by Excel always work.
- **Merged cells** in an uploaded sheet are read only in their first row.
- **Very large uploads.** Uploads of thousands of rows are slow (10,000 employees take about a minute). Gunicorn's timeout is 120 seconds.
- **Full PAN and bank account on the payslip.** The payslip shows these in full, as in the README §11.1 example; lists and other screens mask them.

## Not verified yet

- The test suite runs on SQLite. No PostgreSQL was available on the build machine, so the schema switch in `core/db.py` and the migrations have not yet been run against a real PostgreSQL or Supabase database. The first `migrate` against Supabase is that check (see README_RUN.md).
- Docker images were not built on the build machine (Docker not installed).

## Advances, work location and the daily report time (20-12-2026)

- **Advances drive the draft months.** Giving an advance, changing its monthly cut or deleting it sets that
  person's advance cut in every draft month to what is due (`service.follow_advances`) and works the row out
  again, so the salary sheet, the register and the payslip show it at once. Before, the draft kept the figure
  it had when it was entered, so a new advance (or one whose ₹0 cut was changed later) never reached the salary
  sheet. This also replaces a cut typed in the Excel sheet for that person; other people are not touched.
  A row that cannot take the cut (deductions more than the salary earned) is left as it was, with a message and a
  link to the row. Finalised months never change.
- **An advance given after the month** (dated in December while November is open) is still not cut in that month;
  the message says it is cut from the next month onwards.
- **A ₹0 monthly cut** is allowed (start cutting later), with a message that nothing will be cut until it is set.
- **Saved once.** The Give advance form carries a one-time token kept in a unique column, so pressing Save twice
  (or a slow page sent twice) saves one advance and both presses land on it. The form also ignores a second
  press in the browser.
- **Delete an advance** only while nothing has been cut from it in a finalised month or a full and final
  settlement. The draft months are corrected at once.
- **Work location** (`Employee.work_location`) is free text, no drop-down. Everyone, old and new, starts as
  "New Delhi". It is in the employee form, the employee sheet (an empty cell or a missing column keeps the saved
  place), and is frozen into each salary line, so a month shows where the person worked then.
- **Salary sheet columns.** "Location" and "Advance salary" (the advance cut from that month's salary) are on
  the month page (also without "all columns"), its Excel, the register (print and Excel) and the entry pages.
- **Daily report at 11 PM IST**, window 23:00 to 23:00, copied to `REPORT_EMAIL_CC`. The late email was not a
  time zone mistake: GitHub started the 22:00 IST job 3 h 26 min late. A start up to 12 hours late still reports
  the right day.
- **By take-home, the advance is cut from the amount written** (found on NGTS27's November row). The salary is
  worked out for the amount as before (days, Basic, incentive, ESI, PF) and the advance is then cut, so the person
  is paid the amount less the advance. Before, the incentive grew by the advance, so nothing was really cut. An
  other deduction (uniform, fine, loan) is cut the same way. Income tax stays inside the amount, like ESI and PF.
  Finalised months are not touched (the ESI correction skips any row whose take-home would change).
- **Change one person (Edit) keeps a take-home row by take-home.** The page used to drop the amount and pay the row
  by days present from the profile salary, which changed Basic, incentive and gross. `service.update_line` keeps the amount
  too, so no other caller can drop it.
- **Every salary row must add up** (`payroll/integrity.py`), so a mistake like NGTS27's cannot reach the salary
  sheet again: gross = the earnings, total deductions = PF + ESI + PT + tax + advance + other deduction, net pay =
  gross less deductions and never below zero, employer cost = gross + the employer's PF and ESI, paid + unpaid days
  = the days of the month, the advance and other deduction cut = the ones written, and by take-home net pay = the
  amount less the advance and other deduction. Every path that works a row out ends in `fill_line`, which refuses
  to save a row that fails (the page says so and nothing is saved). The month page, the register and the daily
  report (section "Salary checks", status NEEDS ATTENTION) list any saved row that fails, finalised months too.
- **Draft months follow calculation fixes.** Each row keeps the calculation version it was saved with
  (`engine.ENGINE_VERSION`, now 1.6). A draft month with an older row is worked out again the first time it is
  shown (month page, months list, home, register, payslips and the other reports), logged as `payroll.refresh`.
  Raise the version with every change to how a row is worked out. Finalised months never change: `finalise` works
  the month out again before it locks it anyway.
- **Live check on 20-12-2026:** all 135 saved rows of the four companies (October and November) added up; the one
  wrong row was NGTS27's November row (the advance paid back as incentive).

