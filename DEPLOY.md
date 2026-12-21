# Deployment guide

This guide puts the app on the internet in two separate places:

- **Part A: the production site** on a **VPS** (Ubuntu 22.04 LTS, PostgreSQL 16, Nginx, free HTTPS), at
  `https://inventory.<store-domain>`.
- **Part B: the public demo** on a **different, free host**, with its **own separate database** and fake data only.

The two sites never share a server, a database, a `.env` file or a `SECRET_KEY`. The demo can be wiped every night
because it holds nothing real. The real store's `.env` must never contain the demo settings.

`<store-domain>` stands for the store's own domain. Replace it with the real one on the server only; do not write the
real domain, names or keys into this repository.

> **Not verified:** the VPS provider's screens, plan prices, Backblaze's prices and any free host's terms change often. This guide gives the
> commands and settings the app needs. Check the vendor's own page before you pay or rely on a free plan.

> **Renewal:** many VPS plans are cheap in the first term and cost more at renewal. Note the renewal date and price when you order, and
> check them 60 days before the date, so there is time to renew or to move to another provider with a backup restore (see
> [docs/BACKUP_AND_RESTORE.md](docs/BACKUP_AND_RESTORE.md)).

---

## What you need before you start

| Item | Notes |
|---|---|
| A **VPS** | 1 vCPU, 2 GB of RAM and 50 GB of NVMe disk, with **Ubuntu 22.04 LTS**. That is enough for one shop with 3-4 users, if you follow the Gunicorn and swap steps below. Ubuntu 22.04 comes with Python 3.10 and PostgreSQL 14, but the app needs **Python 3.12 or newer** and **PostgreSQL 16**, so step A3 installs those two separately. Another provider with similar specs works the same way. Paid by the owner. |
| A Backblaze B2 account, and rclone | For the encrypted **off-site backup** (storage outside the server and outside the server provider). Costs almost nothing for this data. Steps you must do by hand are listed at the end of step A11, and the full set-up is in [docs/BACKUP_AND_RESTORE.md](docs/BACKUP_AND_RESTORE.md). |
| The store's domain | The owner adds one DNS record (see step A1). Someone with the domain login must do this. |
| A sender email account for the store | A free Brevo account or a new Gmail, **not** a personal email. See [docs/EMAIL_SETUP.md](docs/EMAIL_SETUP.md). |
| A backup passphrase | A long passphrase that locks the weekly backup e-mail. It is made in step A6 and a copy is kept **outside the server** (the Owner's password manager and the shop's safe). See [docs/BACKUP_AND_RESTORE.md](docs/BACKUP_AND_RESTORE.md). |
| The project's code on the server | By `git clone` of the repository, or by copying the folder. |

Secrets (database password, `SECRET_KEY`, SMTP key, backup passphrase) are typed **only on the server**, inside `.env`. They are never put
in Git, in chat, or in this guide.

---

# Part A: the production site on a VPS

## A1. Point the domain at the VPS

1. Order the VPS (1 vCPU, 2 GB RAM) with **Ubuntu 22.04 LTS**. The provider's e-mail (or its control panel) lists the server's
   **main IP address** and tells you how to get or set the root password (you will turn root login off in the hardening step).
   Use the **main** IP address for the DNS record in the next step and for SSH. If the e-mail also lists an **"Additional IP"**,
   do **not** use that one for DNS.
2. At the place where the domain's DNS is managed, add an **A record**: name `inventory`, value = the VPS IP address.
3. Wait until `inventory.<store-domain>` reaches the VPS (can take from minutes to a few hours). From your computer:
   `nslookup inventory.<store-domain>` should show the VPS IP.

## A2. First login and a safe user

Log in once as `root`. On Windows, open PowerShell and type `ssh root@<VPS IP address>` (the root password is the one
you got from the provider (or set in its control panel); nothing shows on screen while you type it, that is normal). Then:

```bash
apt update && apt upgrade -y
timedatectl set-timezone Asia/Kolkata   # so "2:00 at night" in the backup schedule means 2:00 in India
adduser appuser                      # a normal user that will run the app (choose a strong password)
usermod -aG sudo appuser
```

Set up the firewall so only SSH, HTTP and HTTPS are open:

```bash
ufw default deny incoming
ufw default allow outgoing
ufw limit OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw enable
```

**Add a swap file (keep it, even with 2 GB of RAM).** A new VPS usually starts with no swap (`free -h` shows 0 on the Swap line). Without it, one busy moment (a big import, a
report, `apt` running) can make Linux kill PostgreSQL or Gunicorn. Swap is slow, so it is only a safety net, not extra RAM:

```bash
sudo fallocate -l 1G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swappiness.conf
sudo sysctl --system
free -h                  # the Swap line must now say about 1.0Gi
```

`vm.swappiness=10` tells Linux to use swap only when it really has to.

**Then harden the server now**, with the exact steps in [docs/SECURITY.md](docs/SECURITY.md), section 3: SSH keys only and no root login (3.1),
the firewall with only SSH, HTTP and HTTPS (3.2), fail2ban (3.3) and automatic security updates (3.4). Do not skip them: this server holds
patient names.

From here on, work as `appuser` (`su - appuser`, or a new SSH session: `ssh appuser@<VPS IP address>`).

**One rule for the whole guide:** never put `sudo` in front of a `manage.py` or `pip` command. `sudo` is only for the
lines that show it. A file made by `sudo` by mistake belongs to `root`, and the app then cannot write its log or backups.

## A3. Install the system packages

Ubuntu 22.04 is older than the app in three places: it has Python 3.10 (the app needs 3.12 or newer), PostgreSQL 14 (the app
supports only 16) and an old rclone. So this step has four short parts. Work as `appuser`; `sudo` is only for the lines that show it.

**A3.1 The ordinary packages**

```bash
sudo apt install -y git nginx certbot python3-certbot-nginx curl ca-certificates postgresql-common
```

**A3.2 Python 3.12, with uv**

`uv` is a small, free program (made by a company called Astral) that downloads a chosen Python version and builds a virtual
environment with it. We use it because Ubuntu 22.04 only offers Python 3.10, and the pinned packages in `requirements.lock` need
Python 3.12 or newer. `uv` downloads a ready-made Python 3.12 into your own home folder (`~/.local/share/uv/python`) and leaves the
system's Python 3.10 alone (Ubuntu's own tools need it, so never remove or replace it). Run these as `appuser`, **without** `sudo`:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh      # uv's official installer; it puts uv in ~/.local/bin
export PATH="$HOME/.local/bin:$PATH"                  # so this session finds uv (new sessions find it by themselves)
uv --version
uv python install 3.12                                # downloads Python 3.12 (a few tens of MB)
uv python find 3.12                                   # prints where it is: a path inside ~/.local/share/uv/
```

`python3 --version` will still say 3.10: that is the system's Python and is **not** used by the app. The app uses only the Python in its
own `.venv` folder, which step A5 makes with Python 3.12. Do not delete `~/.local/share/uv`: the `.venv` points into it.

**A3.3 PostgreSQL 16, from the official PostgreSQL (PGDG) repository**

The plain `apt` of Ubuntu 22.04 only has PostgreSQL 14. The PostgreSQL project runs its own apt repository (called PGDG) with 16. These
are the steps from the official page, https://www.postgresql.org/download/linux/ubuntu/ (the script adds the repository and its signing key;
it asks you to press Enter):

```bash
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh
sudo apt update
sudo apt install -y postgresql-16
psql --version           # must say: psql (PostgreSQL) 16.x
pg_lsclusters            # must list one cluster: 16  main  5432  online
```

Always name the version (`postgresql-16`). Do **not** install the plain `postgresql` package: once PGDG is added it means the newest
PostgreSQL, which the app does not support yet. If `pg_lsclusters` also shows a `14 main` line, a wrong package was installed; stop and fix
that before step A4 (a second cluster would use port 5433 and the app could talk to the wrong one).

**A3.4 A current rclone**

`apt` on Ubuntu 22.04 has an old rclone (1.53). Install the official `.deb` from rclone's own site instead:

```bash
dpkg --print-architecture                                        # should say amd64 (on arm64 use the arm64 file instead)
cd ~ && curl -fLO https://downloads.rclone.org/rclone-current-linux-amd64.deb
sudo apt install -y ./rclone-current-linux-amd64.deb
rm rclone-current-linux-amd64.deb
rclone version                                                   # the first line must say v1.60 or higher
```

**Minimum rclone version: 1.60.** The code only uses `copyto --immutable`, `lsjson` and `lsf --dirs-only`, and counts exit code 3 as
"folder not found". `--immutable` is in rclone's changelog since v1.38, so older versions may work, but 1.60 is the floor this guide
asks for: the tests use a fake rclone, so no older version was ever tried with the real one, and the `.deb` above is always newer
than 1.60. If the `.deb` link ever stops working, take the link of the Linux amd64 `.deb` from https://rclone.org/downloads/.
rclone is not updated by `apt upgrade` this way: repeat these four lines now and then (for example every six months) to get the newest one.

## A4. Create the PostgreSQL database

Make a long random password and keep it only for `.env` (a password manager is ideal):

```bash
openssl rand -hex 24          # prints a password made of letters and numbers only
```

Use a password like this one, **with letters and numbers only**. Symbols such as `@ # / : ?` break the
`DATABASE_URL` line in step A6 (the app would read the wrong password and fail to connect).

```bash
sudo -u postgres psql
```

Inside `psql` (replace `<db-password>` with your own; do not reuse any other password):

```sql
CREATE USER storeapp WITH PASSWORD '<db-password>';
CREATE DATABASE storeapp OWNER storeapp;
\q
```

`CREATE USER` makes an ordinary user (not a superuser). Check that PostgreSQL (the 16 from step A3.3) listens on this computer only:

```bash
sudo -u postgres psql -c "SHOW listen_addresses;"     # must say: localhost
sudo ss -ltnp | grep 5432                            # must show only 127.0.0.1 and [::1]
```

There is more about this in [docs/SECURITY.md](docs/SECURITY.md), section 3.5.

## A5. Get the code and install it

```bash
cd ~
git clone <repository-url> store-app
cd store-app
uv venv --seed --python 3.12 .venv              # the app's own environment, made with Python 3.12 from step A3.2 (--seed puts pip into it)
.venv/bin/python --version                      # must say Python 3.12.x (not 3.10)
.venv/bin/pip install -r requirements.lock      # exact, hash-checked versions (see docs/SECURITY.md, section 8)
mkdir -p media backups              # folders for profile photos and backups (the weekly copy needs both to exist)
```

If the repository is private, `git clone` asks for a GitHub login. The simplest way then is to copy the project
folder from your computer instead (for example with WinSCP), without the `.venv` and `.env` folders and files, and without any old `db.sqlite3` (the app no longer uses it).

## A6. Write the `.env` file

First make the secret key (it prints one long line; copy it):

```bash
.venv/bin/python -c "import secrets; print(secrets.token_urlsafe(50))"
```

The app refuses to start on a real server (`DEBUG=False`) if this key is shorter than 50 characters, repeats the same few
characters, or looks like a placeholder such as the one in `.env.example`: it stops with a plain message instead.

Then create and open the file:

```bash
cp .env.example .env
chmod 600 .env                      # only appuser can read it
nano .env
```

In `nano`: move with the arrow keys, type normally, save with **Ctrl+O then Enter**, leave with **Ctrl+X**.

Fill in these lines (use your own values; never paste real secrets anywhere except this file). No spaces around `=`,
no quotes:

```
SECRET_KEY=<the long line you just made>
DEBUG=False
ALLOWED_HOSTS=inventory.<store-domain>
CSRF_TRUSTED_ORIGINS=https://inventory.<store-domain>
ADMIN_URL=<something hard to guess>/
DATABASE_URL=postgres://storeapp:<db-password>@localhost:5432/storeapp
TRUST_PROXY_HEADERS=True
ADMINS=Developer:<developer email>
# BACKUP_EMAIL_TO is left empty: the weekly backup email goes to every active Owner's email.
# BACKUP_KEEP_DAYS=14 is the default: the server keeps the last 14 days of nightly backup files.
BACKUP_PASSPHRASE=<a passphrase of at least 16 characters: see the paragraph below>
# Off-site copy (step A11 and docs/BACKUP_AND_RESTORE.md). Do NOT add the OFFSITE_REMOTE line yet: add it in step A11, after rclone is set up.
# Until then the off-site copy is simply "off" (the nightly job does nothing and sends no alert).
# OFFSITE_REMOTE=b2crypt:
# Warnings from check_backups (these are the defaults):
# CHECK_MAX_DISK_PERCENT=80
# CHECK_MIN_FREE_RAM_MB=100
# RECEPTIONIST_SEES_BUY_PRICE is left out on purpose: the Receptionist is never shown buy prices (docs/SECURITY.md, section 7).
```

Add the `EMAIL_*` lines from [docs/EMAIL_SETUP.md](docs/EMAIL_SETUP.md) once the sender account exists.

**The backup passphrase.** The weekly backup e-mail is encrypted with `BACKUP_PASSPHRASE`; without it `email_backup` sends nothing.
Make one with `.venv/bin/python -c "import secrets; print(secrets.token_urlsafe(24))"`, put it in `.env`, and **keep a copy outside the
server** (the Owner's password manager, and a printed copy in the shop's safe). If it is lost, the e-mailed backups can never be
opened. Details: [docs/BACKUP_AND_RESTORE.md](docs/BACKUP_AND_RESTORE.md).

**Do not add `DEMO_MODE` or `DEMO_MODE_CONFIRM` on this server.** Without them the app has no demo accounts and no
nightly wipe.

## A7. Create the tables and the first Owner

```bash
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createcachetable       # table used for login lockout
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py create_first_owner     # asks for name, username, email, password
.venv/bin/python manage.py check --deploy         # must say: no issues
```

Until the email lines are in `.env`, `check --deploy` shows one warning, `core.W002` ("Emails are only printed, not
sent"). That is expected at this point. Set the email up (step A6 and [docs/EMAIL_SETUP.md](docs/EMAIL_SETUP.md)) and
run the check again: it must then say **no issues**. Any other warning means a line in `.env` is wrong (`core.W004` means that
`BACKUP_PASSPHRASE` is missing or too short).

Then fill in the store details (name, owner, phone, address, bill paper size) after the first login, in
**Users & Settings**.

## A8. Run the tests on PostgreSQL (once)

The tests build their own temporary database, so the database user needs permission to create one. This also runs the
"two bills at once" test, which only means something on PostgreSQL.

```bash
sudo -u postgres psql -c "ALTER USER storeapp CREATEDB;"
.venv/bin/python manage.py test
sudo -u postgres psql -c "ALTER USER storeapp NOCREATEDB;"
```

The last lines must say `Ran ... tests` and `OK`. The tests use their own temporary database (`test_storeapp`), their
own temporary folders and no real email, so the store's real data is not touched. They work with the server's `.env`
as it is: do not change `DEBUG` or anything else for them.

If a test fails here but passes on your own computer, copy the first `FAIL:` or `ERROR:` block and fix that before
the store uses the app. The tests already pass on PostgreSQL 16 on a development computer; this step proves it on the server.

## A9. Run the app with Gunicorn (systemd)

Create the service file (the shell asks for your sudo password):

```bash
sudo nano /etc/systemd/system/store-app.service
```

```ini
[Unit]
Description=Store app (Gunicorn)
After=network.target postgresql.service

[Service]
User=appuser
WorkingDirectory=/home/appuser/store-app
ExecStart=/home/appuser/store-app/.venv/bin/gunicorn config.wsgi:application --workers 1 --threads 2 --timeout 60 --max-requests 500 --bind 127.0.0.1:8000
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now store-app
sudo systemctl status store-app          # should say "active (running)"; press q to leave
```

If it says "failed", read the reason with `sudo journalctl -u store-app -n 40 --no-pager`. It is nearly always a
wrong line in `.env`. After every change to `.env` or to the code, run `sudo systemctl restart store-app`.

`ExecStart` points at `.venv/bin/gunicorn`, so the service runs with the app's own Python 3.12 from step A5, not with the system's Python
3.10. Do not change it to `/usr/bin/python3` or `/usr/bin/gunicorn`. The cron lines in step A11 use `.venv/bin/python` for the same reason.

**Why these numbers (2 GB of RAM, shared with PostgreSQL, Nginx and the system).** One Gunicorn worker with two threads serves 3-4 users
easily, and every extra worker is another full copy of the app in RAM (measure yours with the `ps` command below; do not trust a guess).
`--timeout 60` gives a big import or report a minute before Gunicorn gives up on it (the default is 30 seconds). `--max-requests 500`
restarts the worker after 500 requests, so a slow memory leak can never grow forever. Do **not** start with 3 workers on this server. The 2 GB of this plan leave more room than a 1 GB server would, but start with 1 worker anyway.

**When to try 2 workers.** With 2 GB of RAM this is more likely to be fine than on a 1 GB server, but decide from the numbers, not from the plan size. Watch the server for a week of normal use (run these in the busiest hour, for example Monday morning):

```bash
free -m                                                     # the "available" column
ps -o rss,cmd -C gunicorn                                   # memory of each Gunicorn process (RSS is in KB)
sudo journalctl -u store-app --since "1 day ago" | grep -i -E "timeout|killed|SIGKILL"
```

Change to `--workers 2` only if **all** of these are true: "available" memory stays above about 250 MB, swap in use stays under about
100 MB, and people complain that screens wait for each other (not just "slow"). Go back to 1 worker if "available" drops below
150 MB or swap keeps growing. If it does that even with 1 worker, the plan is too small: move to the next plan of the provider instead of
adding swap. `check_backups` (step A11) also warns by e-mail when free RAM falls under `CHECK_MIN_FREE_RAM_MB`.

Gunicorn listens only on `127.0.0.1`, so the internet cannot reach it directly. Nginx is the only way in. This also protects the
login limits and the HTTPS redirect: see [docs/SECURITY.md](docs/SECURITY.md), section 3.6.

## A10. Nginx and free HTTPS

Make three small files exactly as written in [docs/SECURITY.md](docs/SECURITY.md), section 4 ("Nginx"):

1. `/etc/nginx/conf.d/store-app-limits.conf`: hides the Nginx version and defines the request limits.
2. `/etc/nginx/snippets/store-app-proxy.conf`: the lines that hand a request to the app (they pass on the real visitor address and
   whether the request was HTTPS).
3. `/etc/nginx/sites-available/store-app`: the site itself. It answers 404 for hidden files, backups, logs and source files, limits
   login and forgot-password requests per address, and sets `client_max_body_size 4m` (the biggest upload is an import file of 3 MB).

There is no `/media/` rule on purpose: profile photos are served by the app only to logged-in users.

```bash
sudo ln -s /etc/nginx/sites-available/store-app /etc/nginx/sites-enabled/store-app
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d inventory.<store-domain>      # free certificate; choose "redirect HTTP to HTTPS"
```

Certbot asks for an email address (for expiry warnings; use the store's or the developer's work address) and for
agreement to its terms. It renews the certificate by itself. Check once with `sudo certbot renew --dry-run`.

Open `https://inventory.<store-domain>/`: the login page must appear with the padlock, with **no** "Demo accounts" box. Then run the
`curl` checks at the end of section 4 in [docs/SECURITY.md](docs/SECURITY.md): `/.env` and `/backups/` must answer 404.

The admin site is at `https://inventory.<store-domain>/<your ADMIN_URL>`. It has no login form of its own: log in
to the app as the Owner first, then open that address. It only shows records; every change is made in the app.

## A11. Schedule the backups

Run `crontab -e` as `appuser` and add:

```
0 2 * * * cd /home/appuser/store-app && flock -w 900 /tmp/store-backup.lock .venv/bin/python manage.py backup_db >> logs/backup.log 2>&1
30 2 * * * cd /home/appuser/store-app && flock -w 900 /tmp/store-backup.lock .venv/bin/python manage.py offsite_backup >> logs/backup.log 2>&1
30 2 * * 0 cd /home/appuser/store-app && umask 077 && tar czf backups/media-$(date +\%F).tar.gz media && ls -1t backups/media-*.tar.gz | tail -n +9 | xargs -r rm
0 3 * * 0 cd /home/appuser/store-app && .venv/bin/python manage.py email_backup >> logs/backup.log 2>&1
0 4 * * * cd /home/appuser/store-app && .venv/bin/python manage.py clearsessions >> logs/cron.log 2>&1
0 8 * * * cd /home/appuser/store-app && .venv/bin/python manage.py check_backups >> logs/backup.log 2>&1
```

- **Line 1, the nightly database backup:** it saves a file on the server and deletes the files older than
  `BACKUP_KEEP_DAYS` days (default 14), so there is a rolling set of local copies. It sends no email.
- **Line 2, the off-site copy:** half an hour later it encrypts the newest backup **and the `media/` folder** from the same run and uploads
  both with rclone to `OFFSITE_REMOTE`, then checks that the files are really there with the right size. Until `OFFSITE_REMOTE` is set
  in `.env` it does nothing and says so. It only uploads, it never deletes anything off-site.
- **Line 3** is the weekly copy of the profile photos on the server (the last 8 are kept). **Line 4** is the weekly backup e-mail: every
  Sunday at 3:00 it emails the newest backup file to the Owner. If the file is too big to attach, that e-mail says so loudly and the
  off-site copy is the main backup. **Line 5** removes expired login sessions once a day.
- **Line 6, the daily check at 8:00:** it e-mails a warning if the newest local or off-site backup is more than 2 days old, if the disk is
  more than 80% full, or if free RAM is very low. When everything is fine it sends nothing. If `backup_db`, `email_backup` or
  `offsite_backup` fails, ADMINS and the Owner get an e-mail "Backup failed: <reason>" at once.

Why the commands look like this. Cron starts with an almost empty environment and in your home folder, so every line first does `cd` into the
project, and the app reads its settings from `.env` by itself (nothing has to be exported in cron). `flock -w 900` makes lines 1 and 2 share
one lock file and wait up to 15 minutes for each other, so the two jobs can never run at the same moment and a long job never overlaps itself.
Each line writes to `logs/backup.log`; nothing fails silently, because failures are e-mailed and `check_backups` notices a missing backup the next
morning. Cron uses the server's clock: type `date` once and check it shows India time (step A2 set it). In `crontab -e`, choose `nano` if it
asks for an editor. If an e-mail alert cannot be sent (the mail server is the thing that is down), the reason is still in `logs/backup.log`,
and the 8:00 check fails the same way, so look at the log now and then.

Test it now, one command at a time, reading each answer: `.venv/bin/python manage.py backup_db` (a new file appears in `backups/`),
`.venv/bin/python manage.py email_backup` (the e-mail arrives with a `.json.gz.enc` attachment), then, once the off-site storage is set up (below),
`.venv/bin/python manage.py offsite_backup` and `.venv/bin/python manage.py check_backups`. Then do the **restore drill** before the trial starts, as
written in [docs/BACKUP_AND_RESTORE.md](docs/BACKUP_AND_RESTORE.md) ("Restore drill, including the photos"): it restores the database **and the
media** from the off-site copy onto a spare empty database. A backup that has never been restored is only a hope.

### Steps only you can do by hand (the app cannot do these for you)

1. **Make the Backblaze B2 account** (with 2-step verification), and **a private bucket**. Write down the login in the Owner's password manager.
2. **Make two application keys**: an **upload-only key for the server** (listing and writing, no delete, no read) and a **separate restore
   key** (it can read). Store the restore key and its ID **outside the server only**. Exact steps: [docs/BACKUP_AND_RESTORE.md](docs/BACKUP_AND_RESTORE.md).
3. **Set the bucket's lifecycle rules**: `daily/` files are removed after 30 days, `monthly/` files after about 6 months.
4. **Run `rclone config` on the server** as `appuser`: one B2 remote with the upload-only key, then a **crypt** remote (`b2crypt`) on top of it. rclone asks
   you for a crypt password; **put the crypt password and its salt in the Owner's password manager and in the shop's safe, never only on the server.**
5. Put `OFFSITE_REMOTE=b2crypt:` in `.env` (no restart is needed: each cron run reads `.env` afresh) and run `offsite_backup` once by hand.
6. **Do the restore drill** and write the date of the drill down. Repeat it every three months, and after any change of server, key or passphrase.

The things the Owner must be able to find if the server is lost: the **B2 login**, the **restore key**, the **rclone crypt password and salt**, and the
**`BACKUP_PASSPHRASE`**. Without the last two the off-site files cannot be opened by anybody.

## A12. Finish with the handover checklist

Go through parts 1 to 3 of [docs/HANDOVER_CHECKLIST.md](docs/HANDOVER_CHECKLIST.md) on this server, then with the owner.

## A13. Updating the app later

Always take a backup first, then:

```bash
cd ~/store-app
.venv/bin/python manage.py backup_db
git pull
.venv/bin/pip install -r requirements.lock
.venv/bin/python manage.py migrate
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py check --deploy       # must still say: no issues
sudo systemctl restart store-app
```

---

# Part B: the public demo on a different free host

The demo is for the portfolio and for showing the app to anyone. It uses made-up data only, has its own database, and
is wiped and refilled every night.

## B1. What the free host must offer

Check these on the host's own pages before choosing (free plans change and some limit or stop sleeping apps):

- Runs a Python web app (Python 3.12 or 3.13) with Gunicorn, with free HTTPS on a free subdomain.
- Lets you set **environment variables** (or a `.env` file) that are not committed to Git.
- Gives a **PostgreSQL database that survives restarts** (PostgreSQL is the only database the app supports).
- Can run a **scheduled job once a night** (`python manage.py seed_demo --reset`). If the host has no scheduler, the
  demo still works, but the sample data will not reset by itself and you must run the reset by hand now and then.

The VPS (Part A) is not used for the demo.

## B2. Settings for the demo

Set these on the demo host (not in Git). The two `DEMO_` lines are both required, so demo mode can never be switched on
by one wrong setting:

```
SECRET_KEY=<a different long random string, not the real store's>
DEBUG=False
ALLOWED_HOSTS=<the demo's free hostname>
CSRF_TRUSTED_ORIGINS=https://<the demo's free hostname>
ADMIN_URL=<something hard to guess>/
DATABASE_URL=<the demo's own database, never the real store's>
TRUST_PROXY_HEADERS=True        # only if the host puts a proxy in front of the app; otherwise leave out
DEMO_MODE=True
DEMO_MODE_CONFIRM=yes-this-is-the-public-demo-site-not-the-real-store
```

No email account is needed: the forgot-password and password-change actions are switched off in demo mode, and the
demo never sends mail. Leave the `EMAIL_*` and `BACKUP_*` lines out. The `SECRET_KEY` must be strong here too: with
`DEBUG=False` the app refuses to start with a short, repeating or placeholder key.

## B3. First setup

Install the packages, then run once on the demo host:

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py createcachetable
python manage.py collectstatic --noinput
python manage.py seed_demo
```

Start the app with: `gunicorn config.wsgi:application`. The login page now shows the demo accounts (an Owner and a
Receptionist) and a "Demo" banner.

## B4. The nightly reset

Schedule this once a night on the demo host:

```bash
python manage.py seed_demo --reset
```

It wipes the demo data and fills in fresh fake data, so visitors cannot leave a mess behind. On the demo site every
username starts with `demo.` (a user that a visitor adds gets that prefix automatically), so those are wiped too.
As a safety rule the reset **refuses to run** if the database contains any user without that prefix, and it refuses
to run unless both `DEMO_` settings are present.

## B5. After the demo is live

1. Open it and click through the login page, New Bill and Bills History.
2. Put the demo address in the README, where it says "Live demo: link will be added here after deployment".

---

## Troubleshooting

| Problem | What to check |
|---|---|
| Browser says "Bad Gateway" (502) | `sudo journalctl -u store-app -n 40 --no-pager` and `tail logs/app.log`. Usually `.env` has a mistake. |
| The app or the service stops and prints `SETUP PROBLEM` | Read the message under it: it says which `.env` value is missing or unsafe (`SECRET_KEY` too weak, `DATABASE_URL` missing or not PostgreSQL) and how to fix it. A value that starts with `$` also fails: make a new `SECRET_KEY` with the command in step A6. |
| "password authentication failed" for the database | The password in `DATABASE_URL` has a symbol in it, or differs from step A4. Use letters and numbers only. |
| "Permission denied" on `logs/app.log` or `backups/` | A command was run with `sudo` by mistake. Fix with `sudo chown -R appuser:appuser ~/store-app`. |
| Import says "413 Request Entity Too Large" | `client_max_body_size` in the Nginx file is too small (step A10), then `sudo systemctl reload nginx`. |
| "DisallowedHost" or a 400 error | `ALLOWED_HOSTS` must contain exactly the site address (no `https://`). |
| Login or any save fails with "CSRF verification failed" | `CSRF_TRUSTED_ORIGINS` must be `https://inventory.<store-domain>`. |
| Styles are missing | Run `collectstatic` again and restart the service. |
| The app refuses to start and mentions `DEMO_MODE` | `DEMO_MODE` is on without the confirmation line. On the real store, remove both. |
| `check --deploy` shows warnings | Open `.env`: `DEBUG=False`, a long `SECRET_KEY`, and `ADMIN_URL` not `admin/`. |
| No backup email arrived | Run `email_backup` by hand and read the error. It sends nothing without `BACKUP_PASSPHRASE` (at least 16 characters). Then check the `EMAIL_*` lines and `logs/backup.log`. |
| People see "Too many wrong attempts" | Normal after repeated wrong passwords: wait 15 minutes. The Owner's usual address is not locked out by strangers ([docs/SECURITY.md](docs/SECURITY.md), section 6). |
| A screen says "You are doing this too fast" | Someone called a heavy screen (reports, import, search) far too often. Wait a few minutes. |
| `backups/` has no new file today | Run `backup_db` by hand and read the error. Check the cron line (A11) and `logs/backup.log`. |
| An e-mail "Backup failed: ..." arrived | The text after "Backup failed:" is the reason. Run the command named in the e-mail by hand (`backup_db`, `email_backup` or `offsite_backup`) and read `logs/backup.log`. |
| An e-mail "Backup warning" arrived | `check_backups` found an old backup, a nearly full disk or very little free RAM. Each line says which. Run it again by hand after fixing: `.venv/bin/python manage.py check_backups`. |
| `offsite_backup` says "rclone is not installed" or "failed (exit code ...)" | `rclone version` (must be v1.60 or higher), then `rclone lsd b2crypt:` as `appuser`. A wrong key, a wrong crypt password or a missing `rclone.conf` is the usual reason ([docs/BACKUP_AND_RESTORE.md](docs/BACKUP_AND_RESTORE.md)). |
| Certificate not issued | The A record must already point to the VPS, and ports 80 and 443 must be open. |
