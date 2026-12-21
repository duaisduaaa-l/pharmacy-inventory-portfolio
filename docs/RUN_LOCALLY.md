# Run it locally

## Windows setup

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

## Useful commands

- `python manage.py backup_db`: save a backup on the server and delete the ones older than `BACKUP_KEEP_DAYS` days, default 14 (run every night).
- `python manage.py email_backup`: email the newest backup file, encrypted with `BACKUP_PASSPHRASE`, to the owner (run once a week).
- `python manage.py restore_db <file> --yes`: put a backup back (also the encrypted `.enc` file from the e-mail; it uses or asks for the passphrase).
- `python manage.py check --deploy`: must say "no issues" on the real server.
- `python manage.py seed_demo --reset`: the PUBLIC DEMO site only.

