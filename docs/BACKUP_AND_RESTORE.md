# Backup and restore

The store's data (bills, stock, users, the activity log ...) lives in one database. A backup is a single
file, `backup-YYYY-MM-DD-HHMM.json.gz`, that can bring all of it back. The users' profile photos are separate files in `media/`.

A backup holds patient names and password hashes. So every copy that leaves the server is **encrypted**, and the copy that matters most
(the off-site one) is stored **outside the server and outside the server provider's account**.

## How backups work

Small commands run by themselves, on their own schedules:

| What | Command | When |
|---|---|---|
| A **local copy on the server**, with old copies cleaned up | `python manage.py backup_db` | every night, 2:00 |
| An **encrypted off-site copy** of that backup and of `media/` | `python manage.py offsite_backup` | every night, 2:30 |
| **Email the newest copy** to the owner | `python manage.py email_backup` | once a week, Sunday 3:00 |
| A **health check** that e-mails a warning | `python manage.py check_backups` | every morning, 8:00 |

If `backup_db`, `email_backup` or `offsite_backup` fails, ADMINS (the developer) and every active Owner get an e-mail with the subject
"Backup failed" and the text `Backup failed: <reason>`.

### Every night: `backup_db`

1. Saves `backups/backup-<date>-<time>.json.gz` (about 30 KB for 400 bills; it grows slowly).
2. Opens the file again to prove it can be read. A half-written file is removed, so it never looks like a good backup.
3. Deletes backup files **older than N days**. N is `BACKUP_KEEP_DAYS` in `.env` (default **14**, the lowest allowed
   value is 1). So the server always holds a rolling set of the last N days, one file per night, and never fills up.
   Only files named `backup-<date>-<time>.json.gz` are ever deleted. Other files in the folder, such as the
   `media-<date>.tar.gz` photo copies, are left alone.
4. Sends nothing by email, ever. Only `email_backup` sends a backup.

The file is saved with mode `600` (only the server's own user can read it). These local files are **not encrypted**: they are protected by
file permissions and by access to the server, so keep `backups/` at mode `700` (see `docs/SECURITY.md`, section 3.7).

### Every night: `offsite_backup` (the copy that survives the loss of the server)

1. Takes the **newest** file `backup_db` made, and checks that it can be read.
2. Makes a `tar.gz` of the whole `media/` folder (the profile photos) **in the same run**, so the database copy and the photo copy match in time.
3. Encrypts both with `BACKUP_PASSPHRASE` (AES-256-GCM, `core/backup_crypto.py`; see "How the encryption works" below). The only plain copy is a temporary one in a
   private folder, which is removed when the command ends, also when it fails.
4. Uploads both with rclone to `OFFSITE_REMOTE`, into one folder:

   ```
   daily/2026-12-14-0230/backup-2026-12-14-0200.json.gz.enc
   daily/2026-12-14-0230/media-2026-12-14-0230.tar.gz.enc
   monthly/2026-12-01-0230/...        (a second copy, only on the 1st of each month)
   ```

5. Asks the remote for the folder and checks that **every file is there with exactly the right size**. If not, the command fails and the alert goes out.

It **only uploads**. It never deletes, moves or syncs anything on the remote (it uses only rclone's `copyto`, `lsjson` and `lsf`, with `--immutable`, and the code refuses
any other rclone command). Old copies are removed by the storage's own **lifecycle rule** (below), so the key on the server can be upload-only: somebody who steals the server
cannot wipe the off-site copies.

If `OFFSITE_REMOTE` is empty in `.env`, `offsite_backup` does nothing and says so. A file above `OFFSITE_MAX_FILE_MB` (default 200) is refused, because a file is
encrypted in memory and a small server must not run out of RAM; the alert says so. If the media folder has no files, only the database copy is uploaded.

### Once a week: `email_backup`

Emails the **newest** file in `backups/` to every active Owner (or to `BACKUP_EMAIL_TO` if you set it in `.env`).
The attachment is **encrypted** and is named like `backup-2026-11-16-0200.json.gz.enc`.
Without `BACKUP_PASSPHRASE` in `.env` (at least 16 characters) it sends **nothing**: a backup is never e-mailed in the clear.
It does not make a new backup and it deletes nothing. If the newest file is more than 2 days old, the nightly job has
probably stopped: the email is still sent, but with a warning at the top and in the command's output.

**If the backup is too big to e-mail** (above about 20 MB), the e-mail has **no attachment**, and it says so loudly: the subject ends with
"NO ATTACHMENT: THE OFF-SITE COPY IS THE MAIN BACKUP", the first lines of the text say it again in capitals, and the command prints a warning. In that case do not treat the
e-mail as a backup: the off-site copy is the backup, so check that `offsite_backup` and `check_backups` work.

If the email cannot be sent (wrong SMTP password, no internet) the command **fails loudly** and an alert is attempted. The local copies on the server are not affected.

### Every morning: `check_backups`

E-mails one "Backup warning" to ADMINS and the Owners if **any** of these is true, and sends nothing when all is well:

- there is no local backup, or the newest one is **more than 2 days old** (`backup_db` has stopped);
- the newest **off-site** copy is more than 2 days old, there is none, or the remote cannot be read (only when `OFFSITE_REMOTE` is set);
- the disk is **more than 80% full** (`CHECK_MAX_DISK_PERCENT`);
- **free RAM is very low**: under 100 MB available (`CHECK_MIN_FREE_RAM_MB`; Linux only).

It only reads. If the warning e-mail cannot be sent, the command itself fails, so the log shows it.

### Why several layers

- The **daily local copies** protect against mistakes (a wrong import, data deleted by accident): you can go back to
  any night of the last N days. They need no email account and no internet.
- The **daily off-site copy** protects against losing the server (a failed disk, a deleted account, a thief, ransomware). Honest limit: the data since the last night's
  run (up to a day) is gone if the server is lost.
- The **weekly e-mail** is a second, independent copy in the Owner's mailbox, while the backup is small enough to attach.

Useful options of `backup_db`: `--keep-days 7` (for this one run instead of `BACKUP_KEEP_DAYS`, at least 1) and
`--dir some/folder`. `email_backup`, `offsite_backup` and `check_backups` have `--dir some/folder`.

### Set up the schedule

- **Linux server (VPS):** run `crontab -e` and add these lines (use your own folder names):

  ```
  0 2 * * * cd /home/appuser/store-app && flock -w 900 /tmp/store-backup.lock .venv/bin/python manage.py backup_db >> logs/backup.log 2>&1
  30 2 * * * cd /home/appuser/store-app && flock -w 900 /tmp/store-backup.lock .venv/bin/python manage.py offsite_backup >> logs/backup.log 2>&1
  0 3 * * 0 cd /home/appuser/store-app && .venv/bin/python manage.py email_backup >> logs/backup.log 2>&1
  0 8 * * * cd /home/appuser/store-app && .venv/bin/python manage.py check_backups >> logs/backup.log 2>&1
  ```

  `flock` makes the two nightly jobs wait for each other (up to 15 minutes), so they never overlap. Each line first does `cd` into the project, and
  the app reads `.env` by itself, so cron needs no other settings. The server's time zone must be India time (`timedatectl`, see `DEPLOY.md`).

- **PythonAnywhere:** Tasks tab, add daily tasks:
  `/home/<username>/store-app/.venv/bin/python /home/<username>/store-app/manage.py backup_db`, then the same with `offsite_backup` (rclone must be
  available there; if it is not, use the weekly e-mail and download copies by hand) and `check_backups`.
  Its tasks run daily or hourly, not weekly, so add a daily task that only does something on Sunday:
  `test "$(date +%u)" = 7 && /home/<username>/store-app/.venv/bin/python /home/<username>/store-app/manage.py email_backup`

The exact steps for the chosen host are in `DEPLOY.md`.

### Email settings (in `.env`, never in the code)

The sender account should be a separate mailbox made only for the store (for example a free Brevo account or a
new Gmail with an app password), not anyone's personal email. The alerts use the same account.

```
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=...            EMAIL_PORT=587        EMAIL_USE_TLS=True
EMAIL_HOST_USER=...       EMAIL_HOST_PASSWORD=...
DEFAULT_FROM_EMAIL=Store Backups <sender@example.com>
ADMINS=Developer:developer@example.com
BACKUP_PASSPHRASE=<at least 16 characters, see "The backup passphrase" below>
```

To try it by hand: `python manage.py backup_db`, then `python manage.py email_backup`, and check the owner's inbox.

### The backup passphrase

The weekly e-mail and the off-site files have patient names, phone numbers and the users' password hashes in them, so they are locked with a
passphrase (AES-256). In simple words: a file is useless to anybody who does not have the passphrase, **including you and the developer**.

1. Make it once: `python -c "import secrets; print(secrets.token_urlsafe(24))"`. Put it in `.env` as `BACKUP_PASSPHRASE=...`.
2. **Keep a copy of it outside the server.** Good places: the Owner's password manager, and a printed copy in a sealed envelope in
   the shop's safe. Bad places: the mailbox that receives the backups (anyone who gets into it would have both), and only the
   server's `.env` (if the server is lost, `.env` is lost with it).
3. **If the passphrase is lost, the e-mailed and off-site backups can never be opened. There is no reset and no back door.** While the server
   still exists you can set a new passphrase in `.env` and the next backups use it. The nightly files in `backups/` on the
   server are **not** encrypted, so they stay readable on the server.
4. If the passphrase may have leaked, change it in `.env` and restart the app. Old files still open with the old passphrase, so
   keep the old one as long as those backups matter.

The Owner's mailbox that receives the e-mails should still be private (a strong password and 2-step verification), and the
e-mails should not be forwarded.

### How the encryption works (and what it does not do)

`core/backup_crypto.py` turns the passphrase into a 256-bit key with scrypt (slow on purpose, a fresh random salt for every file) and locks the file with
**AES-256-GCM**. GCM is *authenticated* encryption: if even one byte of a file was changed or damaged, opening it fails ("The passphrase is wrong, or the
file is damaged") instead of restoring something altered. The salt and the file marker are protected too. What it does **not** do: it holds the whole file in
memory (hence `OFFSITE_MAX_FILE_MB`), and the passphrase is the only key, so its safety is the safety of that passphrase (16+ random characters from the command
above are fine; a guessable word is not).

## Off-site storage: Backblaze B2 with rclone crypt

**Why this combination.** It is cheap (the data is tiny, so the bill is close to nothing), it is **outside the VPS provider's account** (if the VPS provider account is lost or
locked, the backups are not), the bucket supports lifecycle rules (so the server never needs the right to delete) and rclone is a plain, well-known program. Honest limit:
B2's screens, key names and prices change; check Backblaze's pages while you follow these steps. Nothing below has been tried against a real B2 account in this project yet:
the tests use a fake rclone. **Do the restore drill below before you rely on it.**

Every file is already encrypted by the app (the passphrase). The rclone **crypt** remote adds a second, independent lock (and hides the file names), so a mistake in one of them
does not expose the data. It means the Owner must hold **two** secrets (the app passphrase and the rclone crypt password), see "What the Owner must hold".

### Steps you must do by hand

1. **B2 account.** Make the account, switch on 2-step verification, store the login in the Owner's password manager.
2. **A private bucket**, for example `my-app-backups-<random>`, with default encryption on and no public access. Remember its name.
3. **Lifecycle rules** on the bucket (B2: bucket settings, "Lifecycle Settings", custom rules). One rule per prefix; "days from uploading to hiding" then
   "days from hiding to deleting":

   | File name prefix | Hide after | Delete after hiding | So a copy lives about |
   |---|---|---|---|
   | `daily/` | 30 days | 1 day | 30 days (one copy every night) |
   | `monthly/` | 180 days | 1 day | 6 months (one copy on the 1st of each month) |

4. **Two application keys** (B2: "Application Keys", restricted to this one bucket):
   - **Server key (upload-only).** Allow only: list buckets, list files, **write files**. Do **not** allow delete files, and do not allow read files. This is the key that
     goes onto the server. If the server is hacked, the attacker can add files but cannot read the backups (they are encrypted anyway) and cannot delete them.
   - **Restore key (read).** The same bucket with list and **read files**. It is **never** put on the server: it lives in the Owner's password manager and is only used for the
     restore drill and for a real restore.
   Write down each key's ID and secret immediately: B2 shows the secret only once.
5. **Install rclone** on the server (the current official `.deb`, version 1.60 or higher, installed in `DEPLOY.md` step A3.4; do not use `apt install rclone`, it is too old on Ubuntu 22.04) and run `rclone config` **as `appuser`** (not with `sudo`):
   - `n` new remote, name `b2`, storage `b2` (Backblaze B2), account = the **server key's ID**, key = its secret, leave the rest as it is.
   - `n` new remote, name `b2crypt`, storage `crypt`, remote = `b2:<bucket name>`, **file name encryption: `off`**, **directory name encryption: `false`**
     (the lifecycle rules above match on the plain prefix `daily/` and `monthly/`; the file *contents* are still encrypted), then let rclone **generate a random password and a
     random salt** (choose the long ones).
   - (With file name encryption off, rclone adds a `.bin` ending to the names **inside B2**. That is normal: through `b2crypt:` the names look as the app made them.)
   - **Copy the crypt password and the salt now** (`rclone config show b2crypt` shows them obscured; use `rclone reveal <obscured text>` on the server to see them) into the Owner's
     password manager and the printed copy for the shop's safe. If they are lost, the off-site files cannot be read by anybody.
   - `chmod 600 ~/.config/rclone/rclone.conf` (rclone does this itself, check it).
6. **Check the connection** as `appuser`: `rclone lsd b2crypt:` (an empty list is fine, an error is not).
7. In `.env` set `OFFSITE_REMOTE=b2crypt:` and run `.venv/bin/python manage.py offsite_backup`, then `.venv/bin/python manage.py check_backups`.
   The first prints "Uploaded and checked: ..." for each file; the second must print "Backups and server look fine."
8. Do the **restore drill** below.

### What the Owner must hold (outside the server, in the password manager and the shop's safe)

| Secret | Why |
|---|---|
| The **B2 login** (and its 2-step device) | To reach the bucket at all. |
| The **restore key** (key ID and secret) | To read the files from a new machine. The server key cannot read. |
| The **rclone crypt password and salt** | Without them rclone cannot give the files back in a readable form. |
| The **`BACKUP_PASSPHRASE`** | Without it the files inside cannot be opened, by anybody. |
| The bucket name and the remote name (`b2crypt`) | To rebuild `rclone.conf` on a new machine. |

Keep these in at least two places (the password manager and a printed sealed envelope in the safe), and never only on the server. If any one of the last two is lost,
the off-site copies are useless.

### Cost (not verified: prices change, check Backblaze's page)

The database backup is about 30 KB for 400 bills and grows slowly; the photos are a few MB. Even at 5 MB for a copy, 30 daily plus 6 monthly copies is under 200 MB: well
inside B2's free first 10 GB of storage at the time of writing, and even without any free tier, 1 GB of B2 storage costs well under Rs 10 a month. So the expected cost is **close to Rs 0 up to a
few hundred rupees a year**, and the VPS is the main yearly cost. The listing, writing and checking calls this uses are very few per day.

## Back up the `media/` folder too

`backup_db` saves the **database only**. The users' **profile photos** are separate small files in the
`media/profile_photos/` folder, so they are **not** in the nightly database backup; `offsite_backup` copies them to the off-site storage in the same run as the database,
and nothing else is stored in `media/`. Without that copy, a restore brings back every user but their photos are gone (the screens then just show
the user's initials, so nothing breaks; each person can upload the photo again from My Profile).

There is also a weekly copy **on the server** (Sunday 2:30; it keeps the last 8):

- **Linux server (VPS):** add this to `crontab -e`:

  ```
  30 2 * * 0 cd /home/appuser/store-app && umask 077 && tar czf backups/media-$(date +\%F).tar.gz media && ls -1t backups/media-*.tar.gz | tail -n +9 | xargs -r rm
  ```

- **PythonAnywhere:** Tasks tab, a weekly (or daily) task:
  `cd /home/<username>/store-app && tar czf backups/media-$(date +%F).tar.gz media`
- **Your own Windows computer:** copy the `media` folder to a safe place (right-click, Send to, Compressed folder).

This local copy is lost together with the server; the off-site one is not. To restore the photos from the **off-site** copy, see the restore drill below. To restore them from a local copy,
after the database restore:

```
tar xzf backups/media-2026-11-16.tar.gz        # puts the profile_photos folder back inside media/
```

(On Windows, copy the saved `media` folder back into the project folder.)

## How to restore

Use this when the server is new or the data was damaged. **Restoring replaces everything in the database.**

1. Get the backup file: the encrypted `.json.gz.enc` file from the off-site storage (see the drill below) or from the weekly e-mail (you need the passphrase), or a plain file from the
   server's `backups/` folder, which has one file per night for the last `BACKUP_KEEP_DAYS` days. Do not unzip it.
2. Set the app up on the (new) server as in `DEPLOY.md`, with a **new, empty database** in `.env`.
3. Create the tables:

   ```
   python manage.py migrate
   python manage.py createcachetable
   ```

4. Load the backup:

   ```
   python manage.py restore_db path/to/backup-2026-11-16-0200.json.gz --yes
   python manage.py restore_db path/to/backup-2026-11-16-0200.json.gz.enc --yes      (an encrypted file)
   ```

   For an encrypted file the command uses `BACKUP_PASSPHRASE` from `.env` if it is there, otherwise it asks for the passphrase (what
   you type is hidden). It never takes the passphrase on the command line, where other people on the server could see it. Add
   `--ask-passphrase` to be asked even when `.env` has one (for example on a new server whose `.env` has a different one). A wrong
   passphrase, or a damaged file, changes nothing.

   Without `--yes` it refuses, because it replaces whatever is in the database.
   The file is checked before anything is deleted, and the delete and the load are one step: if the backup
   cannot be loaded, the command says so and the database is left exactly as it was.
5. Put the profile photos back: `python manage.py decrypt_backup path/to/media-....tar.gz.enc --out /tmp/media.tar.gz`, then `tar xzf /tmp/media.tar.gz` inside the project folder
   (the archive's top folder is `media/`), then delete `/tmp/media.tar.gz`. Skip this if you have no copy.
6. Start the app. Everyone logs in again with their normal passwords. Bill numbers carry on from where they were.

`decrypt_backup <file.enc> --out <new file>` opens one encrypted file (database or media) with the same passphrase rules as `restore_db`. It refuses to overwrite a file.

## Restore drill, including the photos

A backup that has never been restored is only a hope. Do this **before the trial starts, every three months, and after any change of server, key or passphrase.** Use a spare
computer or a spare empty database, **never the real one**. Everything marked by hand needs the Owner's password manager.

1. **Make a fresh copy first:** on the server, `python manage.py backup_db` then `python manage.py offsite_backup` (it must print "Uploaded and checked" for both files).
2. **On the drill computer**, install rclone and make a **new** `rclone.conf` with the **restore key** (read) and the **crypt password and salt** from the password manager:
   a remote `b2` (the restore key) and a remote `b2crypt` on top of it, with the same settings as in the set-up (file name encryption off, directory name encryption false).
   This proves the secrets in the password manager really work, not just the ones on the server.
3. **List and download the newest run folder:**

   ```
   rclone lsf --dirs-only b2crypt:daily/                       # pick the newest folder, e.g. 2026-12-14-0230/
   rclone copy b2crypt:daily/2026-12-14-0230 ./drill           # downloads the two .enc files
   ls -l ./drill                                               # both files are there and not empty
   ```

4. **Set the app up** on the drill computer as in `DEPLOY.md` with a **new empty database**, and `BACKUP_PASSPHRASE` set to the one from the password manager. Then `migrate` and `createcachetable`.
5. **Restore the database:** `python manage.py restore_db ./drill/backup-<date>.json.gz.enc --yes`. It must say "Backup restored (N records)". A wrong or lost passphrase fails here, which is exactly what the drill is for.
6. **Restore the photos:**

   ```
   python manage.py decrypt_backup ./drill/media-<date>.tar.gz.enc --out ./drill/media.tar.gz
   tar xzf ./drill/media.tar.gz          # run this inside the project folder: it fills media/profile_photos/
   ```

7. **Check, with your own eyes:** start the app, log in as the Owner, and see that (a) the number of bills, medicines and users matches what the real store shows, (b) the last bill number is
   right, (c) Users & Settings shows each person's photo, (d) a new bill can be made. Then delete the drill folder and the drill database.
8. **Write down** the date, who did it, which folder was restored, and what went wrong. Fix anything that went wrong before you rely on the backups.

## Retention, in one place

| Where | How long | Removed by |
|---|---|---|
| Server `backups/` (not encrypted) | the last `BACKUP_KEEP_DAYS` days (default 14) | `backup_db` |
| Server `backups/media-<date>.tar.gz` | the last 8 weekly copies | the cron line |
| Off-site `daily/` | about 30 days | the bucket's lifecycle rule (not the server) |
| Off-site `monthly/` | about 6 months | the bucket's lifecycle rule |
| Weekly e-mail | as long as the Owner keeps the mails | the Owner |

## Restore was tested

The restore was tested once on this project, the real way: a database filled with demo data (441 bills, 20 medicines,
8 dealer bills, 562 activity lines, last bill no. 1441) was backed up, then restored into a brand-new empty database.
The counts matched exactly and the Owner could log in. The test suite repeats this on every run
(`core/test_ops.py`: backup, damage the data, restore, compare everything, including the bill counter of **every** store). The off-site upload, its size check, the "never delete" rule, the
failure alerts and the daily check are covered by `core/test_offsite.py` with a **fake rclone** (no real upload happens in the tests).

**Not verified yet:** a real upload to Backblaze B2, a real restore from it, and the photo restore on a real server. That is what the drill above is for.
Do it once on the real store before the trial starts.
