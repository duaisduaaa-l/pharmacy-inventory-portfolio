# Pharmacy Inventory & Billing

A web app for a small pharmacy. It keeps track of **medicine stock** (what came in from dealers, what went out on patient bills),
makes and prints **bills**, warns about **expiry and low stock**, tracks what is owed to **dealers**, and keeps an
**audit trail** of who did what. It is designed for a single business (an owner and a few staff on desktops and phones),
so it is deliberately simple to run: one Django app, one PostgreSQL database, no sign-up, no subscriptions.

> **Author:** Kritika Dua. Built for a real pharmacy client and deployed live in December 2026.
>
> **How this was built:** AI-assisted (Anthropic's Claude Code as a pair programmer). The requirements, business rules and review were mine;
> the AI helped write and test the code. The 764 automated tests, the browser checks in `tools/` and the written security and backup guides
> are included so the result can be verified rather than trusted. I also set up and run the production server myself (Linux VPS, Nginx,
> Gunicorn, HTTPS, firewall, encrypted off-site backups, email).
>
> **About this repository:** this is a cleaned copy of the real project, published with sample data only, so the commit history starts here.
> The original repository (client name, domain and history) is private. Everything in this repository (names, phone numbers, emails, stock,
> prices) is made up.
>
> **Live demo (sample data):** https://claude.ai/artifact/49eLQeWL172p3DuMxXH8Ee (front-end only). To run the full app, see
> [Try it with demo data](#try-it-with-demo-data).

| Dashboard | New Bill |
|---|---|
| ![Dashboard](docs/screenshots/01-dashboard.png) | ![New Bill](docs/screenshots/02-new-bill.png) |

| Printed bill (A5) | Import from Excel / CSV |
|---|---|
| ![Printed bill](docs/screenshots/03-printed-bill.png) | ![Import](docs/screenshots/04-import.png) |

| Settings and colour themes | On a phone |
|---|---|
| ![Settings](docs/screenshots/05-settings.png) | ![Phone](docs/screenshots/06-phone.png) |

All screenshots use the demo's made-up data.

## Features

**Billing**
- New Bill: pick medicines from the saved list (never typed freely); the batch that **expires first is sold first (FEFO)**, and one line can use several batches. Expired stock is never sold.
- Every medicine is **Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic**, and each system is a store of its own: its own name, address, phone, **licence number**, GSTIN and footer line (only what is filled in is printed; nothing is borrowed from another store) and its
  own **series of bill numbers** (each starting at 1001; a bill is always shown with its store, like *Homeopathic #1004* or *Pharmacy #1001*). The Owner types the store details
  in Users & Settings. A cart with more than one system is split into **one bill per system**, saved all-or-nothing in one transaction; one Print click prints each bill on its
  own page, with its own store's details at the top. Filter buttons on Medicines, New Bill, Stock In and Bills History; the picker shows *Medicine name, Company* with a system tag.
- *View Bill* and *Print Bill* only show a draft preview ("Not saved yet"); **only Save Bill saves** and takes stock.
- Printed bill in A2 to A6 paper sizes (default A5), always in the store's teal colour, with the amount in words. Save as PDF through the browser's print dialog. The page margin is 0 and the bill carries its own 10 mm of free space on all four sides, so the browser's header and footer (date, page title, web address) never print, even with "Headers and footers" ticked.
- Bills are never deleted. Staff send a **cancel request** with a reason; the Owner answers *Yes, cancel bill* (stock goes back into the same batches) or *No, keep bill*.

**Stock and dealers**
- Stock is kept per **batch** (batch no., expiry, quantity, buy price, dealer). Stock In from a dealer's bill, or as a **pending order** that becomes stock when marked received.
- Alerts: expired, near expiry (days set by the Owner), stock out, low stock (limit set per medicine).
- Dealer purchase history with search, payments against each dealer bill (never more than is due), and dues per dealer.
- The medicine **Type** list always ends with **Other**, which asks for the type in the user's own words (shown in the Medicines table).
- **Import from Excel / CSV** (with an optional System column) with a preview first: new medicines, stock batches, new dealers (only when an Owner imports; a Receptionist's row with an unknown dealer is skipped), and every bad row with its row number and reason.

**Owner tools**
- Bills History grouped **Year, Month, Date** with counts and totals (bills load only when a date is opened).
- Dashboard and Reports have a **store filter** (All stores, or one store): with All stores each store has its own totals row, with one store only that store's numbers.
- Reports: sales for any date range, **profit** (from each batch's buy price), top medicines, stock value, expiry list, dealer dues.
- **Activity Log** of every action (who, what, when), which nobody can edit. Delete history by period; stock, pending orders, bill numbers and dealer bills that still have money due are never touched.
- Users (Owner and Receptionist roles), store details, bill paper size, expiry alert days, and 6 colour themes.

**Safety and running it**
- Login lockout, 1-hour idle session timeout (configurable), first-login password change, forgot-password with a 6-digit **emailed code** (expires in 10 minutes, 5 tries).
- Nightly local **backups with a rolling 14-day set**, a **weekly, encrypted backup e-mail to the owner**, and a tested restore. Error emails to the developer, log file, HTTPS-only settings, Content-Security-Policy.
- A separate **public demo mode** with fake data that resets every night and blocks risky actions.

## Tech stack (and why)

| Part | Choice | Why |
|---|---|---|
| Language / framework | Python 3, **Django 5.2 (LTS)** | Batteries included (auth, admin, ORM, migrations); long-term support suits a small shop that will not upgrade often. |
| API | **Django REST Framework** | Clear request checks and JSON for the single-page UI, with session login and CSRF (no JWT needed). |
| Database | **PostgreSQL** (the only supported database, also for local development and tests) | Real row locking (`select_for_update`) so two people can never sell the same last unit. |
| Front end | One page: Django template + plain JavaScript and CSS | A clickable prototype came first; reusing it avoided a rewrite and needs no build step and no framework. |
| Static files | **WhiteNoise** | Serves CSS and JS from the app itself, no extra web-server setup. |
| Import | **openpyxl** | Reads `.xlsx` on the server; the browser never parses the file. |
| Images | **Pillow** | Proves a profile photo is a real picture before saving it. |
| Server | **Gunicorn** behind Nginx | The standard, well-documented way to run Django. |

Everything is free and open source. The only running cost is hosting.

## How it fits together

```mermaid
flowchart LR
    B["Browser<br/>one page: template + JS + CSS"] -- "JSON over HTTPS<br/>session cookie + CSRF" --> A["Django app<br/>REST API + business rules"]
    A -- "SQL, transactions,<br/>row locks" --> D[("PostgreSQL")]
    A -- "SMTP" --> M["Email<br/>codes + weekly backup"]
    C["Scheduler (cron)"] -- "backup_db, email_backup, seed_demo --reset" --> A
```

Every permission check and every business rule runs on the server. Hiding a menu item in the browser is not security.

### Database

```mermaid
erDiagram
    DEALER ||--o{ MEDICINE : "default dealer"
    MEDICINE ||--o{ BATCH : "stock lives here"
    DEALER ||--o{ BATCH : supplied
    DEALER ||--o{ PURCHASE : "dealer bill"
    PURCHASE ||--o{ PURCHASE_ITEM : lines
    PURCHASE ||--o{ PAYMENT : "paid in parts"
    PURCHASE |o--o{ BATCH : "received as"
    MEDICINE ||--o{ PURCHASE_ITEM : ""
    USER ||--o{ BILL : "made by"
    BILL ||--o{ BILL_ITEM : lines
    MEDICINE ||--o{ BILL_ITEM : ""
    BILL_ITEM ||--o{ BILL_ITEM_BATCH : "taken from"
    BATCH ||--o{ BILL_ITEM_BATCH : ""
    USER ||--o{ ACTIVITY_LOG : "did"
    USER ||--o{ PASSWORD_RESET_OTP : ""
    BILL_NUMBER_COUNTER { int last_number "one row" }
    STORE_SETTINGS { string store_name "one row" }
    BATCH { string batch_no date expiry int qty_left decimal buy_price bool removed }
    BILL { int number string patient_name decimal total string status }
    BILL_ITEM { string medicine_name decimal price int qty "copied at sale time" }
```

## Key engineering decisions

- **FEFO with batches.** Stock is per batch, and a bill line takes units from the earliest-expiring usable batch first (spanning batches when needed). Each bill line remembers exactly which batches it took from, so a cancel puts every unit back where it came from, and profit can be worked out from the real buy price.
- **Saving a bill is atomic.** In one transaction the batches are **locked** (`select_for_update`), stock is checked again, units are deducted, the bill, lines and batch links are created, the next bill number is taken and the activity log is written. If anything fails, nothing is saved and no number is used. A test runs two saves at once on the last unit: exactly one wins.
- **Bill numbers never repeat.** Each store has its own counter row, updated inside the same transaction, so deleting old history can never make a number come back. A number is unique inside its store (*Homeopathic #1004* and *Pharmacy #1004* are different bills).
- **Permissions on the server.** Every endpoint says who may call it (`IsOwner`, `IsAppUser`); not logged in gives 401, wrong role gives 403. Tests walk every endpoint for every role.
- **An audit log nobody can edit.** All writes go through one helper; saving, updating or deleting a single line raises an error. Only the Owner's period-based *Delete history* can remove lines, and it writes its own entry afterwards.
- **Money and time.** Money is `Decimal` (never float). Times are stored in UTC and shown in India time; "a day" always means a store day, not a UTC day.
- **The bill keeps its own copy of the facts.** Name, company and price are copied onto the bill line at sale time, so later price changes never change an old bill. If the price changed while a bill was being made, the save is refused instead of billing a different amount.
- **Demo can never be switched on by accident.** Demo mode needs two settings, `seed_demo` refuses to run otherwise, and `--reset` refuses to wipe a database that has non-demo users.
- **Security in depth.** Output is escaped everywhere (automated tests save script tags and HTML in every text field and check that the API returns them unchanged and only as JSON, and that the screen code escapes every typed field; a dev-only browser script, run by hand, opens every screen with such text and checks that nothing turns into HTML); a Content-Security-Policy allows only the app's own script; login lockout; one-time hashed email codes; photos are checked and sandboxed; `check --deploy` is clean; the server steps (SSH, firewall, Nginx rules, passphrase, updates) are in [docs/SECURITY.md](docs/SECURITY.md).

## Run it on your computer (Windows)

1. Install Python 3.12 or newer from python.org (tick "Add Python to PATH").
2. Install **PostgreSQL 16**. It is the only database this app supports (for the real server, for local development
   and for the tests). Download it from postgresql.org, or run `choco install postgresql16` if you use Chocolatey.
   The installer asks for a password for the `postgres` user: remember it, and keep the default port 5432.
3. Create a database and a user for the app. Open **SQL Shell (psql)** from the Start menu (press Enter to accept the
   defaults, then type the `postgres` password) and run these two lines, with your own password (letters and numbers only):

   ```
   CREATE ROLE store_dev LOGIN PASSWORD 'your-password-here' CREATEDB;
   CREATE DATABASE store_dev OWNER store_dev;
   ```

   `CREATEDB` lets `python manage.py test` create and delete its own temporary database (`test_store_dev`), so the
   tests never touch your own data.
4. In the project folder: `python -m venv .venv`
5. Activate it: `.venv\Scripts\activate`
6. Install the packages: `pip install -r requirements.lock` (the exact, hash-checked versions; `requirements.txt` only lists what the app needs)
7. Copy `.env.example` to `.env`. Put a real `SECRET_KEY` in it (the command to make one is written inside `.env.example`)
   and set your database address: `DATABASE_URL=postgres://store_dev:your-password-here@localhost:5432/store_dev`
8. Check the setup: `python manage.py check`. `DATABASE_URL` is required: if it is missing or is not a PostgreSQL
   address, the app stops and tells you how to fix it. If you see "connection refused", PostgreSQL is not running:
   start the `postgresql` service in Windows Services.
9. Create the tables: `python manage.py migrate`
10. Create the small table used for login lockout: `python manage.py createcachetable`
11. Create the first Owner account: `python manage.py create_first_owner` (it asks for the details)
12. Start the server: `python manage.py runserver`
13. Open http://127.0.0.1:8000/ and log in as the Owner.

In development, emails (such as the forgot-password code) are printed in the terminal where the server runs.

## Try it with demo data

After steps 1 to 10 above, you can fill the database with made-up data (fake medicines, dealers, patients and about 450 bills) instead of creating your own Owner:

1. Add these two lines to your `.env` (demo mode needs both, so it can never be switched on by accident):

   ```
   DEMO_MODE=True
   DEMO_MODE_CONFIRM=yes-this-is-the-public-demo-site-not-the-real-store
   ```

2. Run `python manage.py seed_demo` (it only runs on an empty database; `--reset` wipes a database whose users are all demo users).
3. Run `python manage.py runserver`, open http://127.0.0.1:8000/ and use the demo logins shown on the login page:
   Owner `demo.owner` or Receptionist `demo.staff`, password `Demo@12345`.

Do not turn demo mode on for a database that holds real data.

## Run the tests

```
python manage.py test
```

The tests run on PostgreSQL, with the same `DATABASE_URL` as the app (setup: steps 2, 3 and 7 above). The database user needs
the `CREATEDB` permission, because the tests make their own temporary database, `test_<name>`, and delete it afterwards. Without
a `DATABASE_URL` they stop with a message that says how to set it.

About 760 tests: FEFO, the atomic bill save (including two saves at once), bill numbers after history deletion,
cancel and restock to the same batches, payment limits, roles on every endpoint, the OTP flow, history deletion,
the four stores, their separate bill numbers and details, the split of a mixed cart, import, backup and restore, demo mode, and the deployment check.

## Project layout

- `config/`: Django settings and main URLs (all secrets come from `.env`).
- `accounts/`: users, roles, login, first login, forgot password, profile.
- `core/`: store settings, activity log, history deletion, permissions, security headers, backup commands, demo data.
- `inventory/`: dealers, medicines, batches, Stock In, pending orders, payments, import.
- `billing/`: bills, FEFO, bill numbers, cancel flow, Bills History, reports.
- `templates/index.html`, `static/`: the single page UI.
- [DEPLOY.md](DEPLOY.md): putting the app on a VPS, and a public demo on a separate free host.
- `docs/`: [Security guide](docs/SECURITY.md), [Backup and restore](docs/BACKUP_AND_RESTORE.md), [Email setup](docs/EMAIL_SETUP.md), [Handover and acceptance checklist](docs/HANDOVER_CHECKLIST.md), [Developer overview](docs/DEVELOPER_OVERVIEW.md).
- `tools/`: dev-only checks that are run by hand (the browser check for XSS, see the security guide).
- `USER_GUIDE.md`: a plain-language guide for the owner and the staff.

## Useful commands

- `python manage.py backup_db`: save a backup on the server and delete the ones older than `BACKUP_KEEP_DAYS` days, default 14 (run every night).
- `python manage.py email_backup`: email the newest backup file, encrypted with `BACKUP_PASSPHRASE`, to the owner (run once a week).
- `python manage.py restore_db <file> --yes`: put a backup back (also the encrypted `.enc` file from the e-mail; it uses or asks for the passphrase).
- `python manage.py check --deploy`: must say "no issues" on the real server.
- `python manage.py seed_demo --reset`: the PUBLIC DEMO site only.

## Licence

All rights reserved. See [LICENSE](LICENSE). The code is public so it can be read and reviewed; it may not be copied,
used or redistributed without the author's written permission.
