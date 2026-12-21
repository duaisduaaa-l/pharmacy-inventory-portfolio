# Security guide

This page is for the developer who sets up and looks after the server. It says what the app already does, what you must
set up on the server, and what to do when something goes wrong. Every command is for Ubuntu 22.04 (the VPS in
[DEPLOY.md](../DEPLOY.md)). Replace `<store-domain>`, `<VPS IP address>` and the other `<...>` parts with your own values, and
never write real passwords, keys or domains in a file that goes to Git.

## 1. What the app does by itself

| Topic | What is in place |
|---|---|
| Passwords | Stored hashed (PBKDF2, 1 million rounds). At least 8 characters with a number and a symbol, not a common password. |
| Login | 1 hour without use ends the session (every request restarts the timer; change it with `SESSION_IDLE_SECONDS` in `.env`). The session cookie is `Secure`, `HttpOnly` and `SameSite=Lax`. Every change needs a CSRF token. |
| Roles | Every API call is checked on the server (Owner or Receptionist), never only hidden in the menu. A test goes through every route as nobody, Receptionist and Owner. |
| Forgot password | A 6-digit code by e-mail, stored only as a keyed hash, valid 10 minutes, usable once, 5 tries per code. |
| Guessing limits | See section 6. |
| Input | Every field has a type, length and range. Bad input is a plain 400 message, never a server error. No raw SQL. |
| Output | Every typed text is escaped on the screens, and the page allows no inline script (Content-Security-Policy). See section 9. |
| Uploads | A profile photo is opened with Pillow (JPG, PNG, WebP, GIF only, 1.5 MB). An import file is at most 3 MB, 5000 rows, and an `.xlsx` that unpacks to more than 50 MB is refused. |
| Files | `.env`, backups, logs, dumps, keys and `CLAUDE.md` are in `.gitignore`, and a test checks it. Photos are only served to logged-in users. |
| Secrets | Everything secret comes from `.env`. A weak or placeholder `SECRET_KEY` stops the app when `DEBUG` is off. |
| Errors | With `DEBUG=False` visitors see a plain page. Error e-mails to the developer carry no cookies, passwords or keys. |
| Backups | The weekly e-mailed backup and the nightly off-site copy are encrypted, a failed backup is e-mailed to the developer and the Owner, and a daily check warns about old backups, a full disk and low RAM (section 5). |
| Packages | `requirements.lock` pins every package with a hash (section 8). |

## 2. Rules to keep

1. `.env` is only on the server (and your own computer), mode `600`, and never in Git, chat or e-mail.
2. Every server has its **own** `SECRET_KEY`, database password and backup passphrase.
3. `DEBUG=False` on the server, always.
4. Nobody works as `root` and nobody puts `sudo` in front of `manage.py` or `pip`.
5. Run `python manage.py check --deploy` after every change to `.env`. It must say **no issues**.

## 3. Harden the server (do once, right after step A2 of DEPLOY.md)

Do these in this order. Keep your first SSH window open until the last test of 3.1 works.

### 3.1 SSH: keys only, no root, no passwords

On your Windows computer, make a key (once) and copy it to the server:

```powershell
ssh-keygen -t ed25519
type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh appuser@<VPS IP address> "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

Open a **new** window and log in with `ssh appuser@<VPS IP address>`. It must not ask for the account password (a key
passphrase is fine). Only then, on the server:

```bash
sudo nano /etc/ssh/sshd_config.d/00-hardening.conf
```

```
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
MaxAuthTries 3
LoginGraceTime 30
X11Forwarding no
AllowUsers appuser
```

The file name starts with `00` on purpose: SSH keeps the **first** value it reads, and Ubuntu cloud images have a
`50-cloud-init.conf` that may switch passwords back on. Check and apply:

```bash
sudo sshd -t                                           # no output means the file is fine
sudo sshd -T | grep -E "^(permitrootlogin|passwordauthentication|allowusers)"
sudo systemctl reload ssh
```

It must show `permitrootlogin no`, `passwordauthentication no` and `allowusers appuser`. In a third window prove that
`ssh root@<VPS IP address>` is refused and that `ssh appuser@<VPS IP address>` still works.

### 3.2 Firewall (ufw): only ports 22, 80 and 443

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw limit OpenSSH          # allows SSH and slows down anyone who retries too fast
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status verbose
```

The status must list exactly SSH, 80 and 443.
Do **not** open 5432 (PostgreSQL) or 8000 (Gunicorn).

### 3.3 fail2ban: block addresses that keep guessing SSH

```bash
sudo apt install -y fail2ban python3-systemd
sudo nano /etc/fail2ban/jail.local
```

```
[DEFAULT]
bantime  = 1h
findtime = 10m
maxretry = 5

[sshd]
enabled = true
backend = systemd

[recidive]
enabled = true
bantime  = 1w
findtime = 1d
maxretry = 3
```

```bash
sudo systemctl enable --now fail2ban
sudo systemctl restart fail2ban
sudo fail2ban-client status sshd      # shows "Currently banned" and the list
```

The app limits login guessing itself (section 6), so no fail2ban rule is needed for the web login.

### 3.4 Automatic security updates

```bash
sudo apt install -y unattended-upgrades
sudo dpkg-reconfigure -plow unattended-upgrades      # answer Yes
sudo unattended-upgrade --dry-run --debug 2>&1 | tail -n 5
```

Security updates are then installed every day. After a kernel update the server asks for a restart: look at
`ls /var/run/reboot-required` once a week and, if the file exists, run `sudo reboot` at a quiet hour (the app comes back by
itself because the service is enabled).

### 3.5 PostgreSQL: only this computer, no superuser

```bash
sudo -u postgres psql -c "SHOW listen_addresses;"     # must say: localhost
sudo ss -ltnp | grep 5432                              # must show only 127.0.0.1 and [::1], never 0.0.0.0
sudo -u postgres psql -c "\du"                         # storeapp must NOT say Superuser, Create DB, Create role
```

The app's database user (`storeapp`) is a normal user with a long random password from `.env`. It may get `CREATEDB` only
for the minute that step A8 runs the tests. The `postgres` superuser is never put in `.env`.

### 3.6 Gunicorn must listen on 127.0.0.1 only

The service file uses `--bind 127.0.0.1:8000`. This matters for more than hiding the port. The app trusts two headers that
only Nginx may set: `X-Forwarded-Proto` (so the HTTPS redirect works) and, with `TRUST_PROXY_HEADERS=True`,
`X-Forwarded-For` (the visitor's address for the login limits). If Gunicorn were reachable from outside, a visitor could
send those headers himself, skip the HTTPS redirect and pretend to come from a new address for every guess. Check:

```bash
sudo ss -ltnp | grep 8000        # must show 127.0.0.1:8000 only
```

### 3.7 File permissions

```bash
chmod 600 ~/store-app/.env
chmod 700 ~/store-app/backups
```

The nightly backup files are created with mode `600` by the app. The weekly photo copy in the cron line of DEPLOY.md uses
`umask 077` for the same reason. `offsite_backup` builds its encrypted files in a private temporary folder (mode `700`, files `600`)
and removes them when it ends. rclone's own settings file holds the B2 key, so it must be private too:

```bash
chmod 700 ~/.config/rclone
chmod 600 ~/.config/rclone/rclone.conf
```

## 4. Nginx

Django already sends these headers on every answer, so **do not repeat them in Nginx** (the browser would see each twice):
`Strict-Transport-Security`, `Content-Security-Policy`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`,
`Permissions-Policy`, `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy`, and `Cache-Control: no-store` on `/api/`.
What Nginx adds is: hiding its version, a second lock on files that must never be served, and request limits per address.

First the settings that belong to the whole `http` block, in their own file:

```bash
sudo nano /etc/nginx/conf.d/store-app-limits.conf
```

```nginx
server_tokens off;                                     # do not tell the world which Nginx version this is

limit_req_zone $binary_remote_addr zone=login:10m rate=10r/m;
limit_req_zone $binary_remote_addr zone=codes:10m rate=6r/m;
limit_req_zone $binary_remote_addr zone=api:10m   rate=30r/s;
limit_req_status 429;
```

The lines both server blocks need to hand a request to the app:

```bash
sudo nano /etc/nginx/snippets/store-app-proxy.conf
```

```nginx
proxy_pass http://127.0.0.1:8000;
proxy_set_header Host $host;
proxy_set_header X-Forwarded-Proto $scheme;
proxy_set_header X-Forwarded-For $remote_addr;         # the real address; the visitor cannot choose it
proxy_set_header X-Real-IP $remote_addr;
proxy_read_timeout 60s;
```

Then the site file (this replaces the short one in step A10 of DEPLOY.md; `certbot --nginx` adds the HTTPS part to it later
and keeps these `location` blocks):

```nginx
server {
    listen 80;
    server_name inventory.<store-domain>;
    client_max_body_size 4m;                           # the biggest upload is an import file (3 MB)

    # Never serve hidden files, leftovers, source files, backups or logs. The app has none of them in its web folders;
    # this is a second lock. (.well-known stays open for the certificate check.)
    location ~ /\.(?!well-known/) { return 404; }
    location ~* \.(env|ini|sql|dump|bak|backup|old|orig|swp|log|gz|tar|zip|enc|py|pyc|md|lock|cfg|toml|ya?ml)$ { return 404; }
    location ~ ^/(backups|logs|media|reference|staticfiles)(/|$) { return 404; }

    # Guessing limits per visitor address (the app has its own, these stop floods before they reach it).
    location = /api/auth/login/       { limit_req zone=login burst=10 nodelay; include snippets/store-app-proxy.conf; }
    location ^~ /api/auth/forgot/     { limit_req zone=codes burst=6  nodelay; include snippets/store-app-proxy.conf; }
    location /api/                    { limit_req zone=api   burst=60 nodelay; include snippets/store-app-proxy.conf; }

    location / { include snippets/store-app-proxy.conf; }
}
```

There is no `/media/` rule on purpose: profile photos are served by the app only to logged-in users.

```bash
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d inventory.<store-domain>      # then choose "redirect HTTP to HTTPS"
curl -sI https://inventory.<store-domain>/.env | head -n 1          # HTTP/2 404
curl -sI https://inventory.<store-domain>/backups/ | head -n 1      # HTTP/2 404
curl -sI https://inventory.<store-domain>/ | grep -i -E "^(server|strict-transport|content-security|x-frame|permissions|cross-origin)"
```

`Server:` must say just `nginx` (no version). If you want to be certain nobody can read the response headers of Nginx's own
error pages (502, 413), add `add_header X-Content-Type-Options "nosniff" always;` together with
`proxy_hide_header X-Content-Type-Options;` in the `server` block.

## 5. Backups: the e-mail and the off-site copy are encrypted

A backup holds patient names and password hashes, so every file that leaves the server (the weekly e-mail and the nightly off-site copy of the
database and of `media/`) is locked with a passphrase: AES-256-GCM, which is *authenticated* encryption (a changed or damaged file is refused, never
restored), with a key made from the passphrase by scrypt and a fresh random salt per file (`core/backup_crypto.py`). Everything about it, including how to
restore and the restore drill, is in [BACKUP_AND_RESTORE.md](BACKUP_AND_RESTORE.md). The short version:

**Key handling for the off-site copy**

- The server holds only an **upload-only** B2 key (list and write, **no delete, no read**). A hacked server can therefore add junk but cannot delete or read the
  off-site backups. Old copies are removed by the bucket's own lifecycle rule. `offsite_backup` itself can only call rclone `copyto`, `lsjson` and `lsf`.
- The **restore key** (it can read), the **rclone crypt password and salt**, the **B2 login** and the **`BACKUP_PASSPHRASE`** are kept **only outside the server**
  (the Owner's password manager and a printed copy in the shop's safe). The server has `BACKUP_PASSPHRASE` in `.env` because it must encrypt; it never needs the restore key.
- If the server is thought to be hacked: revoke the **server key** in B2 and make a new one, change `BACKUP_PASSPHRASE` and the crypt password for new copies, and keep the
  old ones for the old files.
- Alerts ("Backup failed", "Backup warning") never contain the passphrase or a key; they hold a short reason only.

The passphrase, in short:

1. Make the passphrase **once**: `python -c "import secrets; print(secrets.token_urlsafe(24))"` and put it in `.env` as
   `BACKUP_PASSPHRASE=...`. Without it (or if it is shorter than 16 characters) `email_backup` sends **nothing**.
2. **Keep a copy of it outside the server**: in the Owner's password manager, and a printed copy in a sealed envelope in the
   shop's safe. Not in the mailbox that receives the backups, and not only in `.env`: if the server is lost, `.env` is lost.
3. **If the passphrase is lost, the e-mailed backups can never be opened, by anyone, not even the developer.** There is no
   reset and no back door. The nightly files on the server are not encrypted, so while the server lives you can set a new
   passphrase and the next weekly e-mail is readable again.
4. If the passphrase may have leaked, set a new one in `.env` and restart. New e-mails use it; old e-mails still open with
   the old passphrase, so keep that one as long as those backups matter.

## 6. Guessing limits (login and forgot-password)

| Rule | Limit | What it stops |
|---|---|---|
| One username from one address | 5 wrong passwords, then locked 15 minutes | Guessing one account from one place |
| One address, any usernames | 30 wrong passwords in 15 minutes, then that address is locked 15 minutes | One computer trying many accounts |
| One username, from addresses that never logged in as that user | 20 wrong passwords in an hour, then those addresses are locked 15 minutes | A botnet guessing the Owner's password from many addresses |
| Forgot password: asking for a code | 3 per username and 10 per address in 15 minutes | Mail flooding |
| Forgot password: typing a code | 5 tries per code, 20 per address in 15 minutes, and 10 wrong codes per username in an hour (then locked an hour) | Guessing the 6-digit code |
| Import, reports, activity log, searches | Far above what a person does by hand (`LIMITS` in `core/api.py`) | A script that hammers the server |

Good to know: an address that logged in as a user in the last 30 days is "known" and is **not** locked out by strangers
who guess that user's password from elsewhere, so the Owner at the shop keeps getting in during an attack. The price is that a
person on a **new** phone or network can be refused for up to 15 minutes while an attack is going on. The message is always the
same ("Too many wrong attempts. Try again after 15 minutes."), whether the username exists or not.

## 7. Who sees the buy price

The Receptionist is never sent what the shop paid for its stock (buy price of batches, dealer bills, orders, and their totals).
The Owner always is. This is decided on the server, in one place: `can_see_buy_price()` in `core/permissions.py`, which reads
`RECEPTIONIST_SEES_BUY_PRICE` (default `False`). If the Owner decides that the Receptionist may see it, set
`RECEPTIONIST_SEES_BUY_PRICE=True` in `.env`, run `sudo systemctl restart store-app`, and the API and the screens both follow.
In Stock In the Receptionist can still **type** the buy price from the dealer's bill (it is saved for the Owner), but she is not
shown it back.

## 8. Updating packages

`requirements.txt` lists what the app needs (and keeps Django on the 5.2 LTS line, `<5.3`). `requirements.lock` pins every
package, and everything those need, to an exact version with hashes. Install from the lock:

```bash
.venv/bin/pip install -r requirements.lock
```

To check for known vulnerabilities (on your own computer, from the project folder):

```bash
pip install pip-audit
pip-audit -r requirements.lock
```

To update one package, or all of them, and make a new lock (the tool `uv` is only used for this, it is not part of the app):

```bash
pip install uv
uv pip compile requirements.txt --universal --python-version 3.12 --generate-hashes --no-header -P django -o requirements.lock.new
```

Use `-P <package>` for one package or `-U` for all. Put the header lines (the five `#` lines at the top) of the old
`requirements.lock` on top of the new file, replace the old file, then run `pip-audit -r requirements.lock` and
`python manage.py test` on PostgreSQL. Only then deploy: `git pull`, `pip install -r requirements.lock`,
`sudo systemctl restart store-app`. Never move to Django 5.3 or 6 without a planned upgrade; stay on 5.2 LTS.

## 9. Browser check for XSS (dev-only)

The automatic tests (`core/test_xss.py`) save script tags and HTML in every text field, check that the API returns them
unchanged and only as JSON, and check that the screen code escapes every typed field. They do not draw the screens. For that
there is a script that opens every screen in a real Edge browser: `tools/xss_browser_check.js`. It is run by hand, writes test
data, and therefore **refuses to run unless the server is a demo server** (demo mode, fake data).

Run it on a throwaway database, with the Content-Security-Policy off, so that only the app's own escaping is tested.
In PowerShell, from the project folder (create an empty database first, for example `xss_check`, and use its address):

```powershell
$env:DATABASE_URL = "postgres://<user>:<password>@localhost:5432/xss_check"
$env:DEBUG = "True"; $env:CSP_ENABLED = "False"
$env:DEMO_MODE = "True"; $env:DEMO_MODE_CONFIRM = "yes-this-is-the-public-demo-site-not-the-real-store"
python manage.py migrate; python manage.py createcachetable; python manage.py seed_demo
python manage.py runserver 127.0.0.1:8781
```

In a second window:

```powershell
cd tools; npm install                                 # once: installs playwright-core, it uses the Edge already on Windows
$env:XSS_USERNAME = "demo.owner"; $env:XSS_PASSWORD = "<the demo password>"
node xss_browser_check.js http://127.0.0.1:8781
```

It must end with `RESULT: nothing turned into HTML; typed text was shown as plain text.` and `injected: none`. Run it after
every change to `static/js/app.js`, then drop the throwaway database and clear the `DATABASE_URL`, `CSP_ENABLED` and `DEMO_*`
variables. It has been checked in both directions: with escaping broken on purpose it reports the injected `<script>`,
`<img onerror>` and `<svg onload>`.

## 10. Your own computer's PostgreSQL

The same ideas apply on the laptop where you develop, so a database holding even fake data is not open to the network:

* Listen on this computer only. In `psql` as `postgres`: `ALTER SYSTEM SET listen_addresses = 'localhost';`, then restart the
  service (Windows: `Restart-Service postgresql-x64-16` from an administrator PowerShell). Check with
  `Get-NetTCPConnection -LocalPort 5432 -State Listen`: only `127.0.0.1` and `::1` may appear.
* Give the `postgres` superuser a password of its own, different from the app user's, and keep it in a password manager (not
  in `.env`). In pgAdmin: Login/Group Roles, `postgres`, Properties, Definition, Password.
* The app user may keep `CREATEDB` here (the tests need it). On the server it may not (section 3.5).

## 11. Before going live: checklist for the server

- [ ] `sudo ufw status verbose`: only SSH, 80 and 443 are open (3.2).
- [ ] SSH: key login works, `root` and passwords are refused (3.1).
- [ ] `fail2ban-client status sshd` works (3.3). Unattended security updates are on (3.4).
- [ ] PostgreSQL listens on localhost only and `storeapp` is not a superuser (3.5). Gunicorn listens on 127.0.0.1 only (3.6).
- [ ] `.env` mode `600`, `DEBUG=False`, a new long `SECRET_KEY`, a non-default `ADMIN_URL`, `BACKUP_PASSPHRASE` set and copied outside the server.
- [ ] `python manage.py check --deploy` says **no issues**. The tests pass on the server (A8).
- [ ] Nginx has the limits, the file blocks and `server_tokens off` (4), and `curl -I` on `/.env` and `/backups/` gives 404.
- [ ] HTTPS works and `sudo certbot renew --dry-run` succeeds.
- [ ] A backup was e-mailed, **saved from the mailbox, and restored** with `restore_db` on a spare empty database using the passphrase.
- [ ] The **restore drill from the off-site copy** was done on a spare computer with the keys from the password manager, **including the photos** (BACKUP_AND_RESTORE.md), and its date is written down.
- [ ] The server's B2 key is **upload-only**; the restore key, the rclone crypt password and salt and the B2 login are **not** on the server. `~/.config/rclone/rclone.conf` is mode `600`.
- [ ] A test "Backup failed" and "Backup warning" e-mail reached the developer and the Owner (for example run `offsite_backup` with a wrong `OFFSITE_REMOTE`).
- [ ] The passphrase copy is in the Owner's password manager and in the shop's safe.
- [ ] `pip-audit -r requirements.lock` shows no known vulnerabilities.
- [ ] Someone who is not you opened the app as Owner and as Receptionist and tried the Receptionist's screens: no buy prices, no reports.

## 12. If something goes wrong

| What happened | What to do |
|---|---|
| `SECRET_KEY` may have leaked | Make a new one (A6), put it in `.env`, `sudo systemctl restart store-app`. Everybody is logged out and open reset codes stop working. Then check the Activity Log for odd actions. |
| Database password may have leaked | In `psql` as `postgres`: `ALTER USER storeapp WITH PASSWORD '<new password>';` (letters and numbers only), put it in `.env`, restart. |
| E-mail (SMTP) key may have leaked | Revoke it at the mail provider, make a new one, put it in `.env`, restart. |
| Backup passphrase may have leaked | Section 5, point 4. |
| A user's password may be known | Owner: Users & Settings, Reset Password (the user is logged out and must choose a new one). A user who left: Deactivate. |
| Many "Too many wrong attempts" messages in `logs/app.log` | Someone is guessing. Look at the addresses in the log lines; ban a repeat address with `sudo ufw deny from <address>`. |
| The server was copied or stolen | Treat every secret in `.env` as leaked (all of the above), and tell the store owner that the patient names in the database may be exposed. |

## 13. Honest limits

* The login limit protects the Owner from guessing, and it can also make a person on a new network wait up to 15 minutes during an
  attack (section 6).
* A backup is only as safe as its passphrase (and the rclone crypt password). The weekly e-mail is only as recent as the last Sunday; the off-site copy is
  made every night, so if the server is lost up to a day of data is lost, **provided the off-site job really works**: that is why `check_backups` and the restore drill exist.
  Alerts travel by the same e-mail account as the app; if that account is the thing that is broken, an alert cannot arrive (the reason is still in `logs/backup.log`).
* A real upload to Backblaze B2 and a real restore from it have not been tried in this project yet (the tests use a fake rclone): do the drill.
* The nightly backup files on the server are not encrypted; they are protected by file permissions and by access to the server.
* The login page loads its font from Google Fonts, so Google sees the visitor's address. It can be moved onto the app's own
  files later.
* Nobody independent has tested this system by attacking it. This guide and the tests reduce the risk; they do not remove it.
