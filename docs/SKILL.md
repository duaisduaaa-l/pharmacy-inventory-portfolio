---
name: inventory-billing-app
description: Use when working on this Django inventory and billing project for a small pharmacy: running it, testing it, changing models or billing rules, importing data, backups, or deploying.
---

# Inventory and billing app: working guide

## Context
Built for one small pharmacy. Roles: Owner and Receptionist. No multi-tenancy, sign-up or payment gateway. Money is `DecimalField` (2 decimals).

## Everyday commands
- Run: `python manage.py runserver` (needs `.env`; copy `.env.example`, set `SECRET_KEY` and `DATABASE_URL`; PostgreSQL only, see docs/RUN_LOCALLY.md).
- Test: `python manage.py test` (764 tests; PostgreSQL only, the database user needs `CREATEDB`).
- Deploy check: `python manage.py check --deploy`.
- Demo data: `python manage.py seed_demo` (fake data, demo mode only).
- Backup and restore: `backup_db` (nightly, local), `email_backup` (weekly, encrypted with `BACKUP_PASSPHRASE`), `restore_db` (also opens the `.enc` file).
- Packages: install from `requirements.lock`; update as in `docs/SECURITY.md` section 8.
- Layout check (dev-only, by hand): `tools/layout_check.js`, see `docs/HANDOVER_CHECKLIST.md`
- Systems browser check (dev-only, by hand): `tools/systems_browser_check.js`, see `docs/HANDOVER_CHECKLIST.md`
- XSS browser check (dev-only, by hand): `tools/xss_browser_check.js`, see `docs/SECURITY.md` section 9. Run it after changing `static/js/app.js`.
- First Owner: `create_first_owner`.

## Rules you must not break
1. Saving a bill is atomic (transaction plus row locks). Only "Save Bill" saves and deducts stock.
2. FEFO: earliest expiry sells first; expired batches never sell.
3. Use the server price, never the browser's.
4. Bill numbers start at 1001 in each store (system) and never repeat inside a store; always show a number with its store (Homeopathic #1004).
5. Staff never delete bills; Receptionist requests a cancel, Owner approves.
6. Check roles on the server for every action. `core/test_role_matrix.py` lists the Owner-only routes: change it on purpose.
   The Receptionist is never sent buy prices (`can_see_buy_price` in `core/permissions.py`).
7. The activity log is read-only; only the Owner deletes old history, and that is logged.
8. Import: validate on the server, preview, confirm, then write one log entry.

## Style
- Code, comments, commit messages and docs in English. Explain steps in plain words.
- Run the tests after every change and keep them passing.

## Never do
- Commit `.env`, real business or customer data, backups or media files.
- Put real names, phone numbers or emails in code, docs, tests or screenshots. Use `example.com`, `9000000000`-style numbers and fake data.
- Run destructive commands (flush, restore, delete history) on real data without a fresh backup.
- Put the backup passphrase, `SECRET_KEY` or any key in a file, a commit or a chat. They live in `.env` only.

## Where to read more
`README.md`, `DEPLOY.md`, `docs/DEVELOPER_OVERVIEW.md`, `docs/SECURITY.md`, `docs/BACKUP_AND_RESTORE.md`, `docs/HANDOVER_CHECKLIST.md`, `USER_GUIDE.md`.
