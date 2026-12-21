# User guide (for the Owner and the staff)

This guide is for the people who use the inventory and billing app every day. Each task is described in short, plain steps.
The app runs in any browser (Chrome, Edge, Safari), on a computer or a phone.

**There are two kinds of users:**

- **Owner:** can see and do everything (reports, users, settings, dealers, the full record of bills).
- **Receptionist (staff):** can make bills, add stock, look at medicines and see today's bills. A Receptionist cannot delete a bill or change a price.

---

## 1. Logging in

1. Open the app's address in your browser.
2. Type your **Username** and **Password**, then press **Log in**.
3. When you finish work, always **log out**: click your name at the bottom left to open **My Profile**, and press **Log out** there.

**First login:** the Owner gives you a *temporary password*. As soon as you log in, the app asks you to **set your own new password**.
Only you will know it, not even the Owner.

**A password needs:** at least 8 characters, one number and one symbol (such as `@` or `_`). For example: `Shop@2026`.

If you do nothing for about one hour, the app logs you out by itself and shows "Session expired, please log in again". Just log in again.
As long as you keep working, you stay logged in.

---

## 2. Forgot your password?

1. On the login page press **Forgot password?**
2. Type your **username** and press **Send code**.
3. A **6-digit code** is sent to your **email** (check the spam folder too). It works for **10 minutes**.
4. Type the code and a new password, then press **Reset password**.

Good to know:
- You can type a wrong code only **5 times**. After that you must ask for a new code.
- The code goes to the email saved in your profile, so **keep a correct email in My Profile.**
- To change your email, type the new email in **My Profile** and your current password in the **Current password** box.
  The password is needed only for changing the email (not for the name or phone). After 5 wrong passwords you must wait 15 minutes.
- **The email does not open?** Ask the Owner to press **Reset Password** next to your name in *Users & Settings*. The Owner gives you a new temporary password.
- **The Owner forgot the password and the email does not open either?** Contact the person who set up the app.

---

## 3. Making a bill (New Bill)

1. Open **New Bill** in the menu.
2. Type the **Patient name** (required). Age, Address and Phone are *optional*. If you type a phone number it must have 10 digits.
3. Above **Select medicine** there are filter buttons: **All | Homeopathic | Ayurvedic | Allopathic | Electrohomeopathic**. Click one to show only the medicines of that system.
   Then start typing the medicine name (or company) and pick it from the list. Each line reads **Medicine name, Company** with a small system tag, for example
   *Arnica Montana 30C, DemoCo* (Homeopathic), so medicines with the same name from different companies can be told apart.
   You always pick from the list; you never type a medicine name freely.
   - If the medicine is not in the list: press **+ Add new medicine** under the list. The name you typed is copied into the form.
   - A medicine that is **Out of stock** is shown, but it cannot be added.
4. Type the **Qty** and press **Add**. Add all the medicines this way.
   - The batch is chosen **automatically**: the batch that expires first is sold first. You do not choose a batch.
5. When everything is right, press **Save Bill**. **Only then is the bill saved and the stock reduced.**

**Four systems, four stores:** Homeopathic, Ayurvedic, Allopathic (printed as **Pharmacy**) and Electrohomeopathic. Each store has its own name, address, phone,
**licence number** and its own **bill numbers**, which start at 1001. A bill number is always shown with its store, such as **Homeopathic #1004** or
**Pharmacy #1001**: two stores can have the same number, but they are different bills. You can search for *Pharmacy #1001* too.

**Medicines of different systems in one cart?** (for example Homeopathic and Allopathic together) The app **splits the cart into one bill per system
automatically**: each system gets its own bill with the next number of its own store and that store's name, address and licence number. Under the cart, before you press Save,
a note says so, for example *"This cart will make 2 bills: Homeopathic (2 items) and Pharmacy (1 item)."*, and a confirm window opens when you press Save.
All the bills are saved **together**: all or none (if any one medicine has too little stock, nothing is saved). The patient name, age, address and phone stay the same on every bill.
Each bill can be cancelled separately.

**View Bill** and **Print Bill** are *only for looking*. They do not save the bill and do not reduce the stock. The preview says *"Not saved yet"* and *DRAFT*.
If you go back, what you typed is still there. **Clear** removes everything.

Made a wrong bill? See **Cancelling a bill** below. A bill is never deleted.

---

## 4. Printing a bill (on A5 paper)

1. Save the bill (or open the preview with **View Bill**).
2. Above the bill, choose **A5** in **Paper** (the Owner set A5 as the default; you can change it for this bill only).
3. Press **Print** (or **Print Bill**). The browser's print window opens.
4. Choose your printer in **Printer** and A5 (or the paper you loaded) in **Paper size**.
5. Press **Print**.

**A cart made 2 or 3 bills?** The preview shows all the bills one below the other. Press **Print all bills** once: each bill is printed on **its own A5 page**,
one after the other, with its own store's name.

If the bill comes out too small or too big, change **Paper** in the preview and try again.
**Need a PDF?** In the print window choose **Save as PDF** instead of a printer.

The printed bill is always teal, whatever colour the app has. Whether or not **Headers and footers** is ticked in the print window, the date, page title and web address are not printed.
The bill keeps at least 10 mm of free space on all four sides.

---

## 5. Adding stock (Stock In)

When goods arrive from a dealer:

1. Open **Stock In**.
2. Choose the **Firm / Dealer**. Type the dealer's **bill number** (it is written on the dealer's bill) and choose the **Bill date**.
   - The same bill number cannot be used **twice** for one dealer.
   - The bill date cannot be in the future.
3. Choose **Received** in **Status** (the goods have arrived).
4. For each medicine: choose the medicine, type the **Batch no.**, **Expiry month**, **Quantity** and **Buy price**, then press **Add**. (A Receptionist only types the buy price; after saving, only the Owner can see it again.)
   - *Mfg month* (manufacturing month) is optional.
   - An expiry month that has already passed is not accepted.
5. When everything is added, press **Save Stock**. The stock goes up at once.

**Ordered but the goods have not arrived yet?**
Choose **Pending (ordered, not arrived)** in Status and type **Expected by** (the date you expect them). Press **Save Order**.
It appears in **Pending Orders** and the stock does not go up until the goods arrive.

**The goods of a pending order arrived:**
1. Open **Pending Orders** and press **Mark Received** on that order.
2. Type the **date** on the dealer's bill and the **Batch no.** and **Expiry month** of each medicine.
3. Press **Add to stock**.

**Many medicines at once?** Press **Import from Excel / CSV** on the Medicines or Stock In page.
Press **Download sample file**, fill your file the same way, then choose the file. The columns are, in this order: *Medicine name, Company, System, Type, Price, Low stock limit,
Dealer, Batch no, Expiry, Qty, Buy price*. In **System** write Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic (upper or lower case both work; the heading **Category** works too).
If System is empty, the medicine becomes **Homeopathic**. If any other word is written (for example *Unani*), that row is skipped and its row number is shown.
If a medicine is already in the list and its System differs from the file's System, the row is skipped so stock does not end up in the wrong system.
The app first **shows what will happen** (nothing is saved yet), and only after you press **Import** does it save. A bad row is shown with its number and the reason, and is skipped.
A medicine that is already in the list keeps its details; only the new stock is added.
**Only the Owner can create a new dealer.** If a Receptionist's file has a dealer name that is not in the list, that row is skipped with
*"Ask the Owner to add this dealer first."* Ask the Owner to add the dealer in **Dealers & Purchases**, then import the file again.

---

## 6. Medicines and alerts

- The **Medicines** page shows all medicines, their stock and status (In stock, Low stock, Near expiry, Has expired, Stock out).
- Press **Batches** to see all the batches of a medicine with their expiry and quantity.
- The **All | Homeopathic | Ayurvedic | Allopathic | Electrohomeopathic** buttons at the top show the medicines of one system only.
- **+ Add Medicine** adds a new medicine: name, company, **System** (required), **type**, price, **Low stock limit**
  (when the stock falls below it, a "Low stock" alert appears) and dealer. Both the Owner and the Receptionist can add a new medicine.
- **Other** is always the last item in the **Type** list. If you choose **Other**, a **Specify type** box appears (required, up to 30 characters), for example *Ointment* or *Powder*.
  What you type is shown in the Medicines table in place of the type. In an Excel/CSV import, a type that is not in the list (such as *Powder*) automatically becomes **Other** and the written name is kept.
- The System decides which store's name is printed on the bill.
- Only the **Owner** can **Edit** and **Delete**. A medicine that still has stock cannot be deleted.
- The Owner's **Dashboard** has the buttons **All stores | Homeopathic | Ayurvedic | Pharmacy | Electrohomeopathic**. **All stores** shows each store's own totals
  (today and this month); click one store to see only that store's totals, week chart, alerts and cancel requests.
- The **Dashboard** shows the alerts **Expired**, **Near expiry**, **Stock out** and **Low stock**. Click an alert to open that medicine's batches.

**Removed expired goods from the shelf?** The Owner presses **Remove** on that batch. This is written in the Activity Log.

---

## 7. Cancelling a bill

A bill is never deleted. A wrong bill has to be cancelled, and only the **Owner** approves a cancel.

**For the Receptionist:**
1. In **Today's Bills**, press **Request Cancel** on the bill (or open the bill first).
2. Choose a **reason** and send.
3. The bill shows *"Cancel requested"*. Wait for the Owner's answer. The stock does not change until then.

**For the Owner:**
1. In the menu, a **red number** next to **Bills History** shows how many cancel requests are waiting.
2. Open that bill (open its day first). There are two buttons:
   - **Yes, cancel bill:** the bill becomes *Cancelled* and **every medicine goes back into the same batch** it came from.
   - **No, keep bill:** the bill stays as it was (*Paid*).
3. The Owner can also cancel any *Paid* bill directly with **Cancel Bill** (after writing a reason).

---

## 8. The Owner's tools

### Bills History
All bills, grouped by **Year, Month, Date**. Each date shows the number of bills and the total
(cancelled bills are not added to the total). The bills of a date open when you click that date.
At the top you can search by bill number (such as *Pharmacy #1001*), patient name or phone, and filter by status, date or store.

### Dealers & Purchases
Each dealer's deliveries, how much came in, how much was paid and how much is still due.
Press **Record Payment** and type the amount, date and how it was paid (Cash, UPI, Cheque, Bank).
**You cannot record more than the amount still due.** Press **+ Add Dealer** to add a new dealer.

### Reports
- **Sales:** sales for any date range, bills, average bill and **Profit** (selling price minus buying price).
- **Stock** (value of the stock), **Expiry** (goods that expire within 90 days) and **Dealer Dues** (what is owed to dealers).
- At the top there are the buttons **All stores | Homeopathic | Ayurvedic | Pharmacy | Electrohomeopathic**. With **All stores**, *Sales by store* has one row per store; choose one store and all the totals,
  charts, top medicines and *Sales by store* show only that store (in Sales, Stock and Expiry). **Dealer Dues** covers all stores together, because a dealer does not belong to one store.

### Activity Log
Everything done in the app is written down: who, what and when (logins, bills, stock, price changes, cancels ...). **Nobody can edit or delete it.**
You can search it and filter by user, action or date.

### Users & Settings
- **+ Add User:** name, username, email, phone, role (Owner or Receptionist) and a *temporary password*.
  The new user sets their own password at the first login.
- **Edit**, **Reset Password** (a new temporary password), **Deactivate** (login is blocked, but the old record stays) and **Activate**.
- **Store details:** the owner's name and the **Bill paper size** (A2 to A6). Below are **four store boxes** (Homeopathic is the main store). Each box holds that store's
  **name, licence number, GSTIN (optional), phone, address and footer line (optional)**. A bill prints the details of the store whose medicines are on that bill,
  **only the fields that are filled in**. An empty box is simply not printed, and **one store's details are never printed for another store** (each store is a separate business with its own
  licence). A GSTIN has 15 characters, for example 22AAAAA0000A1Z5 (small letters become capitals, and the app tells you if it is wrong). The footer line prints at the very bottom of the bill.
  Write the licence number in one box (separate several numbers with commas).
  Each box shows the **Next bill number** (for example *Pharmacy #1005*): it is only for looking and cannot be changed. It moves on by itself whenever a bill is saved.
  Changing a store's details does not change old bills: they print with the name, address, licence number, GSTIN and footer they were saved with.
- **App colours:** 6 colours. The change applies to everyone. The printed bill's colour does not change.
- **Expiry alert:** how many days before expiry "Near expiry" starts to show.

### Delete history (Owner only)
Old bills, the activity log or dealer purchases can be removed **permanently** (older than 3, 6 or 12 months, between two dates, or all).
The app first shows **how much will be deleted**. **It cannot be undone.** The current stock and pending orders are never touched,
and each store's bill numbers carry on from where they were (a number never repeats).
**A dealer bill with money still due (fully or partly) is never deleted**, so the dealer's balance is not lost.
Before deleting, the app says how many such bills were kept. Once the money is paid in full, that bill can be deleted next time.

---

## 9. Backups (keeping the data safe)

Every night the app **makes a backup by itself and keeps it on the server.** The last 14 days of copies are kept; older ones are removed automatically.
Every **Sunday** the newest backup is also **emailed to the Owner.** Do not delete this email and do not forward it to anyone,
because it holds patient names. Keep the Owner's email account password strong.

The backup file in the email is **locked (encrypted).** Opening it needs a **passphrase** (kept in the app's `.env` file by whoever set up the server).
**If the passphrase is lost, the data cannot be recovered from those emails, by anyone.** So keep a copy of the passphrase
in **two places**: in the Owner's password manager, and a printed copy in a safe place. Do not keep it in the email account that
receives the backups, and not only on the server.

If a Sunday passes without a backup email, tell the person who looks after the server the same day.

Profile photos are in a separate small folder. They are copied once a week, separately.

---

## 10. If something goes wrong

| Problem | What to do |
|---|---|
| "Wrong username or password" | Type the username in small letters. After 5 wrong tries you must wait **15 minutes**. Try again later. |
| "Not enough stock for ... now" | Someone else just sold the same medicine. Check the stock, lower the qty and press Save Bill again. Nothing was saved. |
| "The price of ... changed" | The Owner changed the price while you were making the bill. Look at the bill again and press Save Bill. |
| The page looks old | **Refresh** the browser page (F5). Other people's work shows after a refresh. |
| "Session expired, please log in again" | You were inactive for about an hour. Log in again. |
| The email code did not arrive | Check the spam folder, wait 2 minutes, or ask the Owner to reset your password. |
| Anything else | Tell the person who looks after the app what happened and which screen you were on. |
