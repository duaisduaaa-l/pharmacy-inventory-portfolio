"""Import medicines and stock from an Excel (.xlsx) or CSV file.

Two steps, both done on the server:
  1. analyse()  reads the file and says what WOULD happen (nothing is saved)
  2. commit()   reads it again and saves everything in ONE transaction

Rules (same as the approved demo):
- Only Medicine name, Company and Price are needed. Batch no + Expiry + Qty (all three) add stock too.
- A medicine that is already in the list is NOT changed; only its new stock is added.
- A batch that is already in stock, or has already expired, is refused.
- An unknown dealer is created only when an Owner imports. For a Receptionist the row is skipped with
  "Ask the Owner to add this dealer first." (only the Owner may add dealers).
- Optional System column (also called Category): Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic, any upper/lower case
  (spaces and dashes are ignored, so "Electro-Homeopathic" works too). Empty means
  Homeopathic for a new medicine. Any other word skips the row. It never changes a medicine that is already in the list:
  if the row names a different system than the list has, the row is skipped, so stock never goes under the wrong system.
- A type that is not in the list (Tablet, Capsule, Syrup ...) becomes "Other" and the words from the file are kept as the
  type's text (up to 30 characters; a longer one skips the row).
- Bad rows are skipped and reported with their row number and the reason.
"""
import csv
import io
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.activity import log_activity
from core.models import ActivityLog, System
from core.utils import end_of_month

from .models import MAX_TYPE_TEXT, Batch, Dealer, Medicine
from .serializers import MAX_UNITS

MAX_BYTES = 3_000_000  # 3 MB, same as the demo
MAX_ROWS = 5000
# An .xlsx is a zip file. A tiny one can unpack to gigabytes (a "zip bomb") and fill the server's memory. A real file
# with 5000 rows unpacks to a few MB, so anything above this is refused before it is opened.
MAX_UNPACKED_BYTES = 50_000_000
MAX_ZIP_MEMBERS = 2000
MAX_MONEY = Decimal("99999999.99")  # the biggest price the database column holds (10 digits, 2 after the point)

# Column headings we understand (compared with everything except letters removed, lower case).
COLUMNS = {
    "name": ["medicinename", "medicine", "name", "medicinenames", "item", "itemname"],
    "company": ["company", "companyname", "manufacturer"],
    "system": ["system", "category"],
    "type": ["type", "form"],
    "price": ["price", "sellingprice", "priceperunit", "mrp", "saleprice", "rate"],
    "low": ["lowlimit", "low", "lowstocklimit", "lowstock", "minstock"],
    "dealer": ["dealer", "firm", "firmdealer", "dealername", "supplier"],
    "batch": ["batchno", "batch", "batchnumber"],
    "exp": ["expiry", "exp", "expirydate", "expirymonth"],
    "qty": ["qty", "quantity", "stock", "units"],
    "buy": ["buyprice", "buy", "purchaseprice", "costprice", "cost"],
}
# Compared with everything except letters removed, lower case: "ayurvedic", "Electro-Homeopathic" -> the system's name.
SYSTEMS = {re.sub(r"[^a-z]", "", s.value.lower()): s.value for s in System}
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


# ---------------------------------------------------------------- reading the file
def _cell_text(value):
    """Everything in a cell as plain text (Excel gives numbers and dates as real numbers and dates)."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def check_xlsx_is_not_a_zip_bomb(data):
    """Refuse an .xlsx whose parts unpack to far more than any real spreadsheet. The sizes come from the zip's own
    list, and Python's zipfile never reads more than a part says it has, so this cannot be talked around."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            parts = archive.infolist()
    except zipfile.BadZipFile:
        raise ValidationError("Could not read this Excel file. Save it as CSV and try again.")
    if len(parts) > MAX_ZIP_MEMBERS or sum(part.file_size for part in parts) > MAX_UNPACKED_BYTES:
        raise ValidationError("This Excel file is far bigger than it should be and may be damaged. Save it as CSV and try again.")


def read_rows(upload):
    """The file's rows as lists of text. Raises ValidationError with a plain message if it cannot be read."""
    name = (getattr(upload, "name", "") or "").lower()
    if upload.size > MAX_BYTES:
        raise ValidationError("This file is too big. Keep it under 3 MB.")
    data = upload.read()
    if name.endswith(".xlsx"):
        if not data.startswith(b"PK"):
            raise ValidationError("This does not look like an Excel (.xlsx) file.")
        check_xlsx_is_not_a_zip_bomb(data)
        try:
            from openpyxl import load_workbook

            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            sheet = book.worksheets[0]
            rows = []
            for values in sheet.iter_rows(values_only=True):
                rows.append([_cell_text(v) for v in values])
                if len(rows) > MAX_ROWS + 1:
                    break
        except Exception:
            raise ValidationError("Could not read this Excel file. Save it as CSV and try again.")
    elif name.endswith(".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")  # files saved by older Excel versions
        if "\x00" in text:
            raise ValidationError("This file has characters that cannot be saved. Open it in Excel, save it as CSV again and retry.")
        first_line = text.split("\n", 1)[0]
        delimiter = max([",", ";", "\t"], key=first_line.count)
        try:
            rows = [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
        except csv.Error:  # e.g. a file that is not really text
            raise ValidationError("Could not read this CSV file. Open it in Excel, save it as CSV again and retry.")
    elif name.endswith(".xls"):
        raise ValidationError("Old .xls files are not supported. Save the file as .xlsx or CSV and try again.")
    else:
        raise ValidationError("Choose an Excel (.xlsx) or CSV (.csv) file.")
    rows = [r for r in rows if any(c.strip() for c in r)]  # drop empty lines
    if len(rows) > MAX_ROWS + 1:
        raise ValidationError(f"This file has more than {MAX_ROWS} rows. Split it into smaller files.")
    return rows


# ---------------------------------------------------------------- small parsers
def parse_expiry(value):
    """"03/2028", "2028-03", "Mar 2028", "03-28", a date ... -> the last day of that month, or None."""
    v = str(value or "").strip()
    if not v:
        return None
    m = y = None
    if x := re.fullmatch(r"(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2})?", v):
        y, m = int(x[1]), int(x[2])
    elif x := re.fullmatch(r"(\d{1,2})[-/.](\d{4})", v):
        m, y = int(x[1]), int(x[2])
    elif x := re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})", v):
        m, y = int(x[2]), int(x[3])
        y += 2000 if y < 100 else 0
        if m > 12 and int(x[1]) <= 12:
            m = int(x[1])
    elif x := re.fullmatch(r"(\d{1,2})[-/.](\d{2})", v):
        m, y = int(x[1]), 2000 + int(x[2])
    elif x := re.fullmatch(r"(?:\d{1,2}[-\s])?([A-Za-z]{3})[A-Za-z]*[-\s,]*(\d{2}|\d{4})", v):
        if x[1].lower() in MONTHS:
            m, y = MONTHS.index(x[1].lower()) + 1, int(x[2])
            y += 2000 if y < 100 else 0
    if not m or not y or not (1 <= m <= 12) or not (2000 <= y <= 2100):
        return None
    return end_of_month(f"{y}-{m:02d}")


def parse_number(text):
    """"₹1,250.50" -> Decimal("1250.50"); None if it is not a number."""
    try:
        number = Decimal(re.sub(r"[₹,\s]", "", str(text)))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


# ---------------------------------------------------------------- step 1: analyse
def analyse(rows, today=None, can_add_dealers=True):
    """What importing these rows would do. Returns a dict; nothing is saved.

    can_add_dealers: False for a Receptionist. A row that names a dealer who is not in the list is then skipped.

    result["rows"]  : the good rows, ready for commit()
    result["errs"]  : [{"row": number in the file, "msg": reason}] for rows that will be skipped
    """
    today = today or timezone.localdate()
    result = {"rows": [], "errs": [], "newMeds": 0, "existing": 0, "batches": 0, "newDealers": []}
    if len(rows) < 2:
        result["errs"].append({"row": 1, "msg": "The file has no data rows."})
        return result
    headings = [re.sub(r"[^a-z]", "", str(h).lower()) for h in rows[0]]
    column = {key: next((i for i, h in enumerate(headings) if h in names), -1) for key, names in COLUMNS.items()}
    if column["name"] < 0:
        result["errs"].append({"row": 1, "msg": 'No "Medicine name" column found. Use the sample file\'s headings.'})
        return result

    def get(row, key):
        i = column[key]
        return str(row[i]).strip() if 0 <= i < len(row) and row[i] is not None else ""

    def error(row_no, message):
        result["errs"].append({"row": row_no, "msg": message})

    medicines = {}  # (name, company) lower -> medicine, for medicines already in the list
    by_name = {}
    for m in Medicine.objects.filter(is_active=True):
        medicines[(m.name.lower(), m.company.lower())] = m
        by_name.setdefault(m.name.lower(), []).append(m)
    batch_keys = {(b.medicine_id, b.batch_no.lower()) for b in Batch.objects.all()}
    dealers = {d.name.lower() for d in Dealer.objects.all()}
    seen_new, seen_existing, seen_batches = {}, set(), set()  # seen_new: (name, company) -> company as typed
    new_system = {}  # (name, company) of a medicine that is new in this file -> its system

    for index, row in enumerate(rows[1:], start=2):
        name = " ".join(get(row, "name").split())
        if not name:
            error(index, "Medicine name is empty.")
            continue
        company = " ".join(get(row, "company").split())
        system_text = get(row, "system")
        system = SYSTEMS.get(re.sub(r"[^a-z]", "", system_text.lower())) if system_text else None  # None: empty (or not understood, see below)
        if system_text and system is None:
            error(index, f'{name}: System "{system_text[:30]}" is not understood. Use Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic.')
            continue
        # Which medicine is this row about? (name + company, like the rest of the app)
        existing = None
        if company:
            existing = medicines.get((name.lower(), company.lower()))
        elif len(by_name.get(name.lower(), [])) == 1:
            existing = by_name[name.lower()][0]
        elif len(by_name.get(name.lower(), [])) > 1:
            error(index, f"{name}: more than one company has this medicine. Fill the Company column.")
            continue
        if existing is None and not company:
            # a second row for a medicine that is new in this same file may leave the company empty
            same_name = [k for k in seen_new if k[0] == name.lower()]
            if len(same_name) == 1:
                company = seen_new[same_name[0]]
        key = (name.lower(), (existing.company if existing else company).lower())
        is_new = existing is None and key not in seen_new
        if existing is not None and system and system != existing.system:
            error(index, f"{name}: it is already in the list as {existing.system}, but this row says {system}. "
                         "Fix the row, or change the medicine's system in Medicines first.")
            continue
        if existing is None and not is_new and system and new_system.get(key) not in (None, system):
            error(index, f"{name}: an earlier row in this file makes it {new_system[key]}, but this row says {system}.")
            continue
        line = {"name": name, "company": company, "dealer": " ".join(get(row, "dealer").split()), "batch": get(row, "batch"),
                "existing": existing.pk if existing else None, "isNew": is_new, "hasStock": False}
        # Text longer than the database column would stop the whole import with a server error, so refuse the row.
        too_long = next((label for label, text, limit in (
            ("medicine name", name, 150), ("company", company, 100), ("dealer", line["dealer"], 100),
            ("batch no", line["batch"], 50)) if len(text) > limit), None)
        if too_long:
            error(index, f"{name[:40]}: {too_long} is too long.")
            continue
        if line["dealer"] and not can_add_dealers and line["dealer"].lower() not in dealers:
            error(index, f'{name}: dealer "{line["dealer"][:40]}" is not in the list. Ask the Owner to add this dealer first.')
            continue

        if is_new:  # a medicine that is not in the list yet: needs company and price
            if not company:
                error(index, f"{name}: company is empty.")
                continue
            price = parse_number(get(row, "price"))
            if price is None or price < 0:
                error(index, f"{name}: price is missing or not a number.")
                continue
            if price.quantize(Decimal("0.01")) <= 0 or price > MAX_MONEY:
                error(index, f"{name}: price must be above 0 (and a sensible amount).")
                continue
            low_text = get(row, "low")
            low = Decimal(0) if low_text == "" else parse_number(low_text)
            if low is None or low < 0 or low > MAX_UNITS:
                error(index, f"{name}: low limit is not a number.")
                continue
            kind = " ".join(get(row, "type").split())
            known = next((t for t in Medicine.Type.values if t.lower() == kind.lower()), None)
            if kind and known is None and len(kind) > MAX_TYPE_TEXT:  # a type we do not know is kept as the words of "Other"
                error(index, f"{name}: type is too long (up to {MAX_TYPE_TEXT} characters).")
                continue
            line.update(system=system or System.HOMEOPATHIC.value, price=price.quantize(Decimal("0.01")), low=int(low),
                        type=known or ("Other" if kind else "Tablet"), type_other=kind if kind and known is None else "")

        qty_text, exp_text = get(row, "qty"), get(row, "exp")
        if line["batch"] or qty_text or exp_text:
            if not (line["batch"] and qty_text and exp_text):
                error(index, f"{name}: to add stock, fill Batch no, Expiry and Qty together.")
                continue
            qty = parse_number(qty_text)
            if qty is None or qty <= 0 or qty != qty.to_integral_value() or qty > MAX_UNITS:
                error(index, f"{name}: qty must be a whole number above 0.")
                continue
            expiry = parse_expiry(exp_text)
            if not expiry:
                error(index, f'{name}: expiry "{exp_text}" is not understood. Write it like 03/2028.')
                continue
            if expiry < today:
                error(index, f"{name}: batch {line['batch']} has already expired.")
                continue
            batch_key = (key, line["batch"].lower())
            if (existing and (existing.pk, line["batch"].lower()) in batch_keys) or batch_key in seen_batches:
                error(index, f"{name}: batch {line['batch']} is already in stock.")
                continue
            buy_text = get(row, "buy")
            buy = Decimal(0) if buy_text == "" else parse_number(buy_text)
            if buy is None or buy < 0 or buy > MAX_MONEY:
                error(index, f"{name}: buy price is not a number.")
                continue
            seen_batches.add(batch_key)
            line.update(hasStock=True, qty=int(qty), exp=expiry, buy=buy.quantize(Decimal("0.01")))
            result["batches"] += 1
        elif existing is not None or not is_new:
            error(index, f"{name} is already in the list and this row has no stock to add.")
            continue

        if is_new:
            seen_new[key] = company
            new_system[key] = line["system"]
            result["newMeds"] += 1
        elif existing is not None and key not in seen_existing:
            seen_existing.add(key)
            result["existing"] += 1
        if line["dealer"] and line["dealer"].lower() not in dealers:
            dealers.add(line["dealer"].lower())
            result["newDealers"].append(line["dealer"])
        result["rows"].append(line)
    return result


def summary_json(result, filename):
    """The part of the analysis the screen shows (the rows themselves stay on the server)."""
    return {"file": filename, "newMeds": result["newMeds"], "existing": result["existing"], "batches": result["batches"],
            "newDealers": result["newDealers"], "errs": result["errs"], "importable": len(result["rows"])}


# ---------------------------------------------------------------- step 2: commit
@transaction.atomic
def commit(user, rows, filename):
    """Save the good rows. All or nothing: if anything fails, nothing is saved."""
    # analyse again NOW, so the answer is true even if stock changed since the preview
    result = analyse(rows, can_add_dealers=user.is_owner)
    if not result["rows"]:
        raise ValidationError("There is nothing to import in this file.")
    dealer_cache, med_cache = {}, {}
    new_meds = new_batches = 0

    def dealer_for(name):
        if not name:
            return None
        key = name.lower()
        if key not in dealer_cache:
            found = Dealer.objects.filter(name__iexact=name).first()
            if found is None and not user.is_owner:  # analyse() already skips these rows; this is a second lock
                raise ValidationError(f'Dealer "{name[:40]}" is not in the list. Ask the Owner to add this dealer first.')
            dealer_cache[key] = found or Dealer.objects.create(name=name)
        return dealer_cache[key]

    try:
        for line in result["rows"]:
            dealer = dealer_for(line["dealer"])
            key = (line["name"].lower(), line["company"].lower())
            medicine = Medicine.objects.get(pk=line["existing"]) if line["existing"] else med_cache.get(key)
            if medicine is None:
                medicine = Medicine.objects.create(
                    name=line["name"], company=line["company"], system=line["system"], default_dealer=dealer, type=line["type"], type_other=line["type_other"],
                    price=line["price"], low_stock_limit=line["low"])
                med_cache[key] = medicine
                new_meds += 1
            if line["hasStock"]:
                Batch.objects.create(medicine=medicine, batch_no=line["batch"], expiry=line["exp"], qty_left=line["qty"],
                                     buy_price=line["buy"], dealer=dealer or medicine.default_dealer)
                new_batches += 1
    except IntegrityError:
        raise ValidationError("Someone changed the stock while importing. Nothing was saved. Please try again.")
    skipped = len(result["errs"])
    log_activity(user, ActivityLog.Action.IMPORTED,
                 f"{str(filename)[:100]}: {new_meds} medicine{'' if new_meds == 1 else 's'} added, {new_batches} "
                 f"batch{'' if new_batches == 1 else 'es'} of stock added"
                 + (f", {skipped} row{'' if skipped == 1 else 's'} skipped" if skipped else ""))
    return {"newMeds": new_meds, "batches": new_batches, "skipped": skipped, "newDealers": result["newDealers"]}
