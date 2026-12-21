# Features and engineering decisions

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


## Database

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

