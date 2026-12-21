# Email setup (forgot-password codes and the weekly backup)

The app sends two kinds of email: the 6-digit **forgot-password code**, and the **weekly backup** to the owner.
(The nightly backup stays on the server and sends no email, see [BACKUP_AND_RESTORE.md](BACKUP_AND_RESTORE.md).)
Both go through one SMTP account that is set in `.env`. Nothing is hard-coded and no key is ever put in the code.

**Use a sender account made only for the store** (a free Brevo account, or a new Gmail), never a personal email.
The SMTP key is put into `.env` by whoever runs the server; it is never shared in chat or committed to Git.

While developing on your own computer you do not need any of this: emails are printed in the terminal.

## Option A: Brevo (free plan)

1. Create a free Brevo account with the store's own email address.
2. In Brevo, add and verify the sender address you want people to see (for example the store's new email).
3. Open the SMTP & API page and create an **SMTP key**. Note the SMTP login shown there.
4. Put this in `.env` (on the server, and on your computer if you want to try it):

   ```
   EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
   EMAIL_HOST=smtp-relay.brevo.com
   EMAIL_PORT=587
   EMAIL_USE_TLS=True
   EMAIL_HOST_USER=<the SMTP login from Brevo>
   EMAIL_HOST_PASSWORD=<the SMTP key>
   DEFAULT_FROM_EMAIL=Store Name <the verified sender address>
   ```

Check Brevo's current free-plan limits before relying on it (a small store needs only a few emails a day).

## Option B: a new Gmail account made for the store

1. Create a new Gmail account for the store and turn on 2-step verification.
2. Create an **app password** for "Mail" (Google account, Security, App passwords).
3. Put this in `.env`:

   ```
   EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
   EMAIL_HOST=smtp.gmail.com
   EMAIL_PORT=587
   EMAIL_USE_TLS=True
   EMAIL_HOST_USER=<the new gmail address>
   EMAIL_HOST_PASSWORD=<the 16-letter app password>
   DEFAULT_FROM_EMAIL=Store Name <the new gmail address>
   ```

## Who gets the emails

- **Forgot-password code:** the email saved on that user's own profile.
- **Weekly backup (`email_backup`, once a week):** every active Owner's email, or the addresses in `BACKUP_EMAIL_TO` if you set it.
  The attachment is encrypted, and `BACKUP_PASSPHRASE` must be set or nothing is sent (see [BACKUP_AND_RESTORE.md](BACKUP_AND_RESTORE.md)).
- **Server error mails:** the addresses in `ADMINS` (format `ADMINS=Name:name@example.com`).

## Test it (do this once, then once more on the server)

```
python manage.py sendtestemail owner@example.com     # a plain test mail
python manage.py backup_db                           # saves a backup on the server (never sends email)
python manage.py email_backup                        # emails the newest backup file, encrypted, to the owner (needs BACKUP_PASSPHRASE)
python manage.py check --deploy                      # must say: no issues
```

Then open the app, click "Forgot password?" for a real user, and check that the code arrives.
If a mail does not arrive: check the spam folder, the SMTP login and key, and `logs/app.log`.
