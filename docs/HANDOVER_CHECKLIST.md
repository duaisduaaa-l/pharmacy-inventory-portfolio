# Handover and acceptance checklist (a template: run it with the business owner before a trial starts)

Tick each box together with the owner. A box that cannot be ticked is a fix to make before handover.
Use the production server, not your own computer, for parts 1 to 3.

## What was already checked by the developer

- 764 automated tests pass (stock rules, bills, the four stores, roles, import, backup, restore, demo, deployment check).
- Every screen was opened as the **Owner** and as the **Receptionist**, on a desktop width and a phone width, in a real
  Microsoft Edge browser: no errors, no blocked scripts, nothing scrolling sideways.
- Script tags and HTML typed into any text field come back from the server unchanged and only as JSON, and the screen code escapes them
  (automated tests, they run with `manage.py test`). A separate dev-only browser script, `tools/xss_browser_check.js`, opens every screen of a
  demo copy with such text and checks that nothing turns into HTML; it is run by hand and was run before release. Run it again after any
  change to `static/js/app.js` (see `docs/SECURITY.md`).
- The four systems (Homeopathic, Ayurvedic, Allopathic, Electrohomeopathic), each a store of its own: the automatic tests cover the medicine field and its
  migration, each store's own bill number series (and the migration of the old numbers and counter, and of an old backup file), the store details with licence
  numbers and the copy of them onto each bill, the split of a mixed cart into one bill per system (all or nothing, store names, stock first-expiry-first),
  the filters, the search by *Pharmacy #1001*, the reports, the import column and the screen code. A separate dev-only browser script, `tools/systems_browser_check.js`, opens the screens of a demo copy in a real Edge browser:
  filter buttons, picker (name, company, tag), Add Medicine, the store details with GSTIN and footer (and no borrowing from another store), the next bill number, the store filter of the dashboard and the reports, a cart with 3 systems, the confirm window, 3 bills each with the next number of its own store and its own
  store name, address and licence number, the fourth store, the search by *Pharmacy #N*, and one Print
  click that gives **3 A5 pages** (it counts the pages of the PDF the browser makes). It is run by hand on a freshly seeded demo database
  (`SYSTEMS_PASSWORD=<demo password> node systems_browser_check.js <address>`, see the top of the file) and passed before release;
  run it again after any change to `static/js/app.js`.
- The layout: one shared field system in `static/css/app.css` (every input, dropdown, button and filter chip in a row is 44 px high, labels are one line, help text and links
  sit below the row; the Actions buttons of a table row (Batches, Edit, Delete ...) are always on ONE line, the other columns wrap or hide to make room, and the card layout keeps them in one row too). `tools/layout_check.js` measures it in a real Edge browser on every screen (login, Dashboard, New Bill, Stock In, Medicines with its windows, Pending Orders,
  Dealers & Purchases, Bills History, the bill preview and print view, the four Reports tabs, Activity Log, Users & Settings with its windows, My Profile, and the
  Receptionist's screens) at **1920, 1536, 1366, 1024 and 390 px**: boxes level in each row, labels on one line, table headings on the side of their cells, no price, number, date, bill number or short word broken in the middle (only long names wrap, between words), and nothing scrolling
  sideways. It also saves a screenshot of every screen (`--shots <folder>`). Run by hand on a demo server
  (`LAYOUT_PASSWORD=<demo password> node layout_check.js <address>`), it ended with *no layout problems found*; it was also run on data full of very long names.
- Not checked by automated tests: the **real printer**, your own server (PostgreSQL there) and your real email account. That is what this list is for.

---

## 1. Server and security (on the real server)

- [ ] The app opens at the store's own address with the padlock (HTTPS). `http://` jumps to `https://`.
- [ ] `python manage.py check --deploy` says **no issues**.
- [ ] The server is hardened as in [`docs/SECURITY.md`](SECURITY.md) (SSH keys only, firewall, fail2ban, automatic updates, Nginx limits) and the
      checklist in its section 11 is ticked.
- [ ] The Owner decided whether the Receptionist may see buy prices. The default is no (`RECEPTIONIST_SEES_BUY_PRICE`, `docs/SECURITY.md` section 7).
- [ ] `DATABASE_URL` in `.env` is the store's own PostgreSQL database (the app refuses to start without a PostgreSQL address).
- [ ] `.env` has `DEBUG=False`, a long secret `SECRET_KEY`, the right `ALLOWED_HOSTS`, and an `ADMIN_URL` that is **not** `admin/`.
- [ ] `DEMO_MODE` is **not** in the real store's `.env`. The login page shows **no** "Demo accounts" box and no "Demo" banner.
- [ ] The `/admin/` address does not open the admin. The secret one does, only for an Owner who is already logged in to
      the app (it has no login form of its own), and it only shows records: nothing can be added, changed or deleted there.
- [ ] The tests were run on PostgreSQL on the server (`python manage.py test`, see `DEPLOY.md` step A8), including the
      "two bills at once" test, and pass. (They already pass on PostgreSQL 16 on a development computer; this proves the server.)
- [ ] The first Owner was made with `create_first_owner` (not a shared or default password).
- [ ] Store details are filled in: name, owner name, phone, address, bill paper size.

## 2. Email and backups

- [ ] `python manage.py sendtestemail <owner email>` arrives (see `docs/EMAIL_SETUP.md`).
- [ ] "Forgot password?" for a real user: the 6-digit code arrives within a minute, and it resets the password.
- [ ] `python manage.py backup_db` saves a new file in `backups/` and sends no email.
- [ ] `BACKUP_PASSPHRASE` is set in `.env` (at least 16 characters), and **a copy is kept outside the server**: in the Owner's password manager and
      in the shop's safe. The Owner knows that if it is lost, the e-mailed backups can never be opened.
- [ ] `python manage.py email_backup` emails the newest file, **encrypted** (`.json.gz.enc`), and the **e-mail with the file arrives at the owner**.
- [ ] The nightly backup (`backup_db`) is scheduled (cron or the host's scheduled task). **The next morning `backups/` has a new file.**
- [ ] The weekly email (`email_backup`, Sunday) is scheduled, and **the first Sunday email really arrived**.
- [ ] `BACKUP_KEEP_DAYS` in `.env` is what you want (default 14). After two weeks `backups/` holds about that many nightly files, not more.
- [ ] The weekly copy of the `media/` folder is scheduled.
- [ ] The restore was tried **once, from the saved `.json.gz.enc` e-mail attachment with the passphrase,** on a spare empty database and the app opened with the same bills and stock (`docs/BACKUP_AND_RESTORE.md`).
- [ ] An error email reaches the developer (make a deliberate error once, or check `ADMINS` is set), and `logs/app.log` is being written.

## 3. Real printer and real devices

- [ ] Print a bill on the **store's printer on A5 paper**. The whole bill fits, nothing is cut, the text is readable.
      Do it once with **Headers and footers** ticked in the print window: no date, page title or web address is printed,
      and there is free space on all four sides.
- [ ] Try the **Paper** box on the bill preview with the paper actually in the tray (A5 or A4). Settings keeps the saved default.
- [ ] "Save as PDF" from the print window gives a good PDF.
- [ ] Make a cart with medicines of **two systems** (and then three). **Print all bills** gives one A5 page per bill, each with its own store's name, address,
      phone and **licence number** at the top and *Bill No: Pharmacy #1001* style numbers,
      and the printer prints them one after the other.
- [ ] Open the app on the **staff member's phone** and the owner's phone: login, New Bill, Stock In and Today's Bills are easy to use.
- [ ] Open it in Chrome and Edge on Windows (and Safari if anyone uses a Mac or iPhone).

---

## 4. Owner: go through every screen

- [ ] **Login**: wrong password shows a clear message; 5 wrong tries lock for 15 minutes.
- [ ] **Dashboard**: the store buttons (All stores / each store) work: with All stores each store has its own row in *Sales by store*, with one store only that store's totals, week chart,
      alerts and cancel requests show. Today's sales and this month look right against the bills; alerts (Expired, Near expiry, Stock out, Low stock) show real medicines.
- [ ] **Medicines**: add one, edit its price (it appears in the Activity Log as a warning), try to delete one that still has stock (it refuses).
      The form asks for the **System** (Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic); it will not save without one. The buttons All / Homeopathic / Ayurvedic /
      Allopathic / Electrohomeopathic filter the list. In the **Type** list, **Other** is last; choosing it shows a **Specify type** box (up to 30 characters, needed), and the Medicines
      table shows what was typed. An old medicine of type Other (no words yet) shows "Other" until the Owner edits it.
- [ ] **After this update is installed:** every medicine that was already in the list is now **Homeopathic**. The Owner goes through the list once and
      changes the **Ayurvedic**, **Allopathic** and **Electrohomeopathic** medicines (Edit, System). Then fill the **four store blocks** in Users & Settings: name, **licence
      number**, GSTIN (optional), phone, address and footer line (optional). The names are placeholders until then: My Homeopathic Store, My Ayurvedic Store, My Pharmacy,
      My Electrohomeopathic Store. A box left empty is **not printed**: nothing is ever borrowed from another store (each store is a separate business with its own licence).
      "Next bill number" under each store is only shown; check it matches what the next bill of that store really gets.
- [ ] **Bill numbers after the update:** all the old bills are in the **Homeopathic** series with their numbers unchanged, and the next Homeopathic bill continues after the
      highest number ever used (also if old bills were deleted). The other three stores start at **1001**. A bill is shown everywhere with its store: *Homeopathic #1004*, *Pharmacy #1001*.
      Old bills keep printing with the store name, address and phone they were saved with.
- [ ] **Import from Excel / CSV**: use the store's real medicine list. Check the preview counts and the bad-row messages before pressing Import.
      The staff's Excel template has the columns *Medicine name, Company, System, Type, Price, Low stock limit, Dealer, Batch no, Expiry, Qty, Buy price*.
      An empty System means Homeopathic; a word that is not Homeopathic, Ayurvedic or Allopathic skips that row with its row number.
      A dealer name in the file that is not in the list is created (Owner only).
- [ ] **Stock In (Received)**: enter a real dealer bill. The same dealer bill number a second time is refused.
- [ ] **Stock In (Pending)** then **Pending Orders > Mark Received**: stock appears only after receiving.
- [ ] **New Bill**: two medicines; one of them split across two batches (the earlier expiry goes first). View Bill saves nothing; Save Bill reduces the stock.
- [ ] **New Bill with two or three systems** in one cart: the note under the Summary says *"This cart will make 2 bills: ..."*; Save Bill asks to confirm;
      then there is one bill per system, each with its own number and store name, and the stock of every medicine went down. Try a cart where the last
      medicine has too little stock: nothing is saved at all. Cancel one bill of the cart: only that bill is cancelled.
      The picker lines read *Medicine name, Company* with a small system tag (two companies with the same medicine name can be told apart).
- [ ] **Bills History**: Year, Month, Date open correctly; search by bill number (also *Pharmacy #1001*), patient name and phone. The buttons All / Homeopathic / Ayurvedic /
      Allopathic / Electrohomeopathic show only that store's bills (and their counts and totals); each row has a system tag (hover for the store name).
- [ ] **Cancel**: send a request as a Receptionist, then **Yes, cancel bill** as Owner; the medicines are back in the **same batches**. Try **No, keep bill** too.
- [ ] **Dealers & Purchases**: record a part payment; try paying more than is due (refused).
- [ ] **Reports**: Sales for a date range, Profit, Stock, Expiry, Dealer Dues all match what the owner expects. With **All stores**, *Sales by store* has one row per store
      and adds up to the total; with one store chosen, every number and the *Sales by store* row are that store's only. Dealer Dues has no store filter.
- [ ] **Activity Log**: every step above is listed with the right user and time; search and filters work.
- [ ] **Users & Settings**: add a Receptionist with a temporary password; deactivate and re-activate her; reset her password; change a colour theme.
      Change a store's name, address or licence number: the next bill of that store is printed with the new details, older bills are not changed.
- [ ] **Delete history** (only on a copy or test data, never on the real records): the confirmation shows the counts; stock and bill numbers are untouched afterwards.
      A dealer bill with money still due (unpaid or part paid) is **kept**, and the confirmation says how many.

## 5. Receptionist: go through every screen

- [ ] **First login**: the temporary password forces her to set her own (8+ characters, a number and a symbol).
- [ ] The menu has only: Dashboard, New Bill, Stock In, Medicines, Pending Orders, Today's Bills, My Profile. No Reports, Dealers, Bills History, Activity Log or Users.
- [ ] **New Bill** and **Stock In** work as above; she can add a medicine from the drop-down list and use the Import.
      An Import row with a dealer who is not in the list is skipped with "Ask the Owner to add this dealer first."
- [ ] **Medicines**: she can view and add, but has no Edit or Delete, and cannot change a price.
- [ ] **Today's Bills**: only today's bills; **Request Cancel** works; she cannot cancel by herself.
- [ ] **My Profile**: she can change her name, phone, photo and password. Changing her **email** asks for her current password.
- [ ] If she types an Owner-only address in the browser, she gets a "not allowed" answer, not data.

## 6. Questions to ask the owner

- [ ] GST: when is it needed? (The bill says "GST: Later" for now.)
- [ ] Does the bill need a **discount** or a **payment mode** (cash, UPI)?
- [ ] **Returns:** is a partial return needed? (Today a bill is cancelled as a whole.)
- [ ] Which **medicine limits** (low stock) should be set, and how many days before expiry should "Near expiry" start (default 30)?
- [ ] Which **reports** does the owner want that are not there?
- [ ] Is the **existing medicine list** (and opening stock) in Excel? Import it before the trial.
- [ ] Who receives the weekly backup email? Is that mailbox private and safe?

## 7. Things the owner should know (honest limits)

- The screen does **not** refresh by itself. If someone else changed something, press F5.
- There is no offline billing: it needs the internet.
- No GST yet, no discounts, no partial returns, no stock transfer between shops.
- Profile photos are not in the nightly backup (they are copied weekly, separately).
- The backup email is not encrypted: the owner's mailbox must stay private.
- If the backup passphrase is lost, the e-mailed backups can never be opened (there is no reset). The nightly files on the server are not encrypted.
- The emailed copy is weekly. If the server is lost completely, up to a week of data can be lost (the server's own nightly copies go with it).

## 8. During the 1 to 2 month trial (check often at first)

- [ ] Every Sunday a backup email arrives, and every morning `backups/` has a new file. If either is missing, tell the developer the same day.
- [ ] Once a week: look at the Activity Log for odd actions, and at `logs/app.log` for errors.
- [ ] Note every confusing screen or message the staff mention, and every wrong number.
- [ ] After the first week: compare the app's stock with the physical shelf for a few medicines.

## Sign-off

| | Name | Date |
|---|---|---|
| Developer | | |
| Owner | | |
