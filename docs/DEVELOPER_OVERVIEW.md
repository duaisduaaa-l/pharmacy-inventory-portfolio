# Developer overview

A Django web app that tracks medicine stock and bills patients for one small pharmacy.
Read this first, then `README.md`, `DEPLOY.md` and `docs/HANDOVER_CHECKLIST.md`.

## What it does
- Stock is kept per batch with expiry dates. Medicines are sold first-expiring-first (FEFO). Expired batches are never sold.
- Patient bills, dealer purchases and payments, alerts (expired, near expiry, stock out, low stock), and a read-only activity log.
- Every medicine belongs to one **system** (Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic). Each system is a store with its own name, address, phone, licence
  number, GSTIN and footer line, none of them borrowed from another store (`core.StoreSettings` for the Homeopathic main store, `core.StoreProfile` for the others) and its own bill number series (`BillNumberCounter`, one row per store;
  a bill number is unique per (store, number)). The store's details are copied onto each bill when it is saved. A cart with
  medicines of more than one system is split into one bill per system, in one transaction (`billing/services.py`, `create_bills`).
- Two roles: **Owner** (full access) and **Receptionist** (daily work only). Roles are enforced on the server.
- Built for a single business. No multi-tenancy, no sign-up, no payment gateway.

## Stack and layout
Python 3.12+, Django 5.2 LTS, Django REST Framework, PostgreSQL (the only supported database: server, local development and tests, set with `DATABASE_URL`), WhiteNoise, gunicorn, openpyxl, Pillow.

| Folder | Holds |
| --- | --- |
| `config/` | Settings and main URLs. Secrets are read from `.env`. |
| `accounts/` | Custom user model (Owner / Receptionist), login and password rules. |
| `core/` | Store settings and the activity log. |
| `inventory/` | Dealers, medicines, batches, purchases, payments. |
| `billing/` | Bills, bill items, bill number counter. |
| `templates/`, `static/` | Pages, CSS and JavaScript (talks to a JSON API). |

Money uses `DecimalField` with 2 decimal places.

## Rules the code must keep
- Saving a bill is atomic (one transaction with row locks). Only "Save Bill" saves and reduces stock.
- The server price is used, never the price sent by the browser.
- Bill numbers start at 1001 in each store and never repeat inside a store, even after history is deleted. Show a number with its store (`bill_ref`, `billRef`).
- Staff never delete bills. A Receptionist requests a cancel; the Owner approves or rejects.
- Import (CSV/XLSX): server validates, shows a preview with row errors, imports only after confirmation.
- Activity log is read-only. Only the Owner can delete old history, and that is logged.

## Security and secrets
- Session login with CSRF. Guessing limits per username, per address and per forgot-password code. Forgot password sends an email OTP.
- The weekly backup e-mail is encrypted (`BACKUP_PASSPHRASE`). A weak `SECRET_KEY` stops the app. The Receptionist is never sent buy prices.
- Everything about the server and the checks is in `docs/SECURITY.md`; `tools/xss_browser_check.js` is a dev-only browser check.
- Layout rules are shared, never fixed page by page: `--h` (44 px) is the height of every control in a row, a field is a one-line label plus its box, rows of fields are
  `.fgrid` (equal columns, same top) or `.fline` (a button at the end), help text goes in `.hint` below the row. `tools/layout_check.js` measures every screen at 4 widths.
- Never commit `.env`, real business data, backups or media files. Use `example.com` in docs.
- The public demo uses fake data only (`seed_demo`, `DEMO_MODE`).

## Run, test, deploy
1. `python -m venv .venv` then activate it, `pip install -r requirements.lock`.
2. Install PostgreSQL 16 and create a local database and user (README.md, "Run it on your computer"). Copy `.env.example`
   to `.env`, set a real `SECRET_KEY` and your `DATABASE_URL` (required), then `python manage.py migrate` and `python manage.py runserver`.
3. Tests: `python manage.py test` (764 tests pass on PostgreSQL 16; the database user needs `CREATEDB`).
4. Backup and restore: `backup_db` and `restore_db` (verified on PostgreSQL: bills, totals, counter and stock match).
5. Deployment: follow `DEPLOY.md` Part A (a small VPS, Ubuntu 22.04, Python 3.12 with uv, PostgreSQL 16, gunicorn, Nginx, free SSL).

## Not covered yet
- GST rates, HSN codes and GSTIN checks beyond the format (the bill says "GST: Later").
- Discounts, payment modes, partial returns and offline billing.
- Running the test suite and the printer check on your own server: use `docs/HANDOVER_CHECKLIST.md`.
