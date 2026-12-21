/*
 * DEV-ONLY check, run by hand (it is not part of `manage.py test`). See docs/HANDOVER_CHECKLIST.md.
 *
 * It opens the screens for the three systems (Homeopathic, Ayurvedic, Allopathic) in a real Edge browser and checks what the
 * automatic tests cannot see: the filter buttons, the medicine picker (name + company + system tag), the Add Medicine form, a cart
 * with medicines of 3 systems (the notice, the confirm window, 3 bills, 3 store names), one Print click giving one A5 page per
 * bill (it counts the pages of the PDF the browser makes), the cancel buttons per bill, Bills History, Reports, Settings, and
 * the same for a Receptionist.
 *
 * It WRITES TEST DATA (a medicine, bills, a store rename that it puts back), so it refuses to run unless the server is the
 * public-demo kind (DEMO_MODE on, fake data). Run it on a freshly seeded demo database: it uses the demo medicines by name.
 *
 *   cd tools && npm install            (installs playwright-core, uses the Edge that is already on Windows)
 *   SYSTEMS_PASSWORD=<the demo password> node systems_browser_check.js http://127.0.0.1:8000
 */
const { chromium } = require("playwright-core");

const BASE = (process.argv[2] || "http://127.0.0.1:8000").replace(/\/$/, "");
const OWNER = process.env.SYSTEMS_USERNAME || "demo.owner";
const STAFF = process.env.SYSTEMS_STAFF_USERNAME || "demo.staff";
const PASSWORD = process.env.SYSTEMS_PASSWORD || "";
const out = [];
const ok = (name, cond, extra) => out.push((cond ? "PASS  " : "FAIL  ") + name + (!cond && extra !== undefined ? "   -> " + JSON.stringify(extra) : ""));

// fetch() inside the page: the same session and CSRF cookie as the screens use
const apiOn = (page) => (method, path, body) => page.evaluate(async ([method, path, body]) => {
  const m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
  const r = await fetch(path, { method, credentials: "same-origin", body: body === undefined ? undefined : JSON.stringify(body),
    headers: { "Content-Type": "application/json", "X-CSRFToken": m ? decodeURIComponent(m[1]) : "" } });
  let d = null; try { d = await r.json(); } catch (e) {}
  return { status: r.status, data: d };
}, [method, path, body]);

async function login(page, user) {
  await page.goto(BASE + "/");
  await page.waitForSelector("#lg-user");
  await page.fill("#lg-user", user);
  await page.fill("#lg-pass", PASSWORD);
  await page.click("button[type=submit]");
  await page.waitForSelector("#nav");
}
const go = async (page, v) => { await page.click(`#nav [data-go=${v}]`); await page.waitForTimeout(400); };

(async () => {
  if (!PASSWORD) { console.error("Set SYSTEMS_PASSWORD (the demo accounts' password)."); process.exit(2); }
  const info = await (await fetch(BASE + "/api/public/")).json();
  if (!info.demo) {
    console.error("REFUSED: this server is not in demo mode. The check writes test data, so it only runs against a demo site.");
    process.exit(2);
  }
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("dialog", d => d.dismiss());
  await page.addInitScript(() => { window.__prints = 0; window.print = () => { window.__prints++; }; });

  await login(page, OWNER);
  const api = apiOn(page);
  // The store names as they are now: the check compares with them, and puts them back at the end.
  const ORIGINAL = (await api("GET", "/api/store/")).data;
  const NAMES = { h: ORIGINAL.stores[0].name, a: ORIGINAL.stores[1].name, p: ORIGINAL.stores[2].name, e: ORIGINAL.stores[3].name };

  // ---------------- Medicines screen
  await go(page, "medicines");
  const labels = await page.locator(".sys-filter button").allTextContents();
  ok("medicines: filter buttons All | Homeopathic | Ayurvedic | Allopathic | Electrohomeopathic", JSON.stringify(labels) === JSON.stringify(["All", "Homeopathic", "Ayurvedic", "Allopathic", "Electrohomeopathic"]), labels);
  ok("medicines: table has a System column", (await page.locator("thead th", { hasText: "System" }).count()) === 1);
  await page.click('.sys-filter button[data-s="Ayurvedic"]');
  await page.waitForTimeout(200);
  let tags = await page.locator("tbody tr td[data-l=System]").allTextContents();
  ok("medicines: Ayurvedic filter shows only Ayurvedic rows (4 or more)", tags.length >= 4 && tags.every(t => t.trim() === "Ayurvedic"), tags);
  await page.click('.sys-filter button[data-s="Allopathic"]');
  tags = await page.locator("tbody tr td[data-l=System]").allTextContents();
  ok("medicines: Allopathic filter shows only Allopathic rows (4 or more)", tags.length >= 4 && tags.every(t => t.trim() === "Allopathic"), tags);
  await page.click('.sys-filter button[data-s="Electrohomeopathic"]');
  tags = await page.locator("tbody tr td[data-l=System]").allTextContents();
  ok("medicines: Electrohomeopathic filter shows only Electrohomeopathic rows (3 or more)", tags.length >= 3 && tags.every(t => t.trim() === "Electrohomeopathic"), tags);
  await page.click('.sys-filter button[data-s="All"]');

  // ---------------- Add medicine form
  await page.click('[data-a="med-add"]');
  await page.waitForSelector("#m-name");
  const order = await page.locator(".modal label.f > span").allTextContents();
  ok("add medicine: fields in the asked order", JSON.stringify(order) === JSON.stringify(["Medicine name", "Company name", "System", "Type", "Price per unit (₹)", "Specify type", "Low stock limit", "Firm / Dealer"]), order);
  ok("add medicine: System starts empty and has the 4 systems", JSON.stringify(await page.locator("#m-system option").allTextContents()) === JSON.stringify(["Select system", "Homeopathic", "Ayurvedic", "Allopathic", "Electrohomeopathic"]));
  await page.fill("#m-name", "Zz Test Syrup " + Date.now()); await page.fill("#m-company", "Zz Company"); await page.fill("#m-price", "55"); await page.fill("#m-low", "5");
  await page.click('[data-a="m-ok"]');
  await page.waitForSelector("#m-err:not([hidden])");
  ok("add medicine: no system -> friendly message", (await page.textContent("#m-err")).includes("Choose the system"), await page.textContent("#m-err"));
  // the Type list: Other is last; choosing it shows a "Specify type" box that is needed
  const typeOptions = await page.locator("#m-type option").allTextContents();
  ok("add medicine: 'Other' is the LAST type in the list", typeOptions.length > 1 && typeOptions[typeOptions.length - 1] === "Other", typeOptions);
  ok("add medicine: 'Specify type' is hidden until 'Other' is chosen", !(await page.locator("#m-typeother").isVisible()));
  await page.selectOption("#m-type", "Other");
  ok("add medicine: choosing 'Other' shows 'Specify type' (30 characters)", (await page.locator("#m-typeother").isVisible()) && (await page.getAttribute("#m-typeother", "maxlength")) === "30");
  await page.selectOption("#m-system", "Ayurvedic");
  await page.click('[data-a="m-ok"]');
  await page.waitForFunction(() => (document.querySelector("#m-err") || {}).textContent && document.querySelector("#m-err").textContent.includes("Specify the type"));
  ok("add medicine: 'Other' without words is refused with a plain message", (await page.textContent("#m-err")).includes("Specify the type (up to 30 characters)."), await page.textContent("#m-err"));
  await page.fill("#m-typeother", "Herbal Powder");
  await page.selectOption("#m-system", "Ayurvedic");
  await page.click('[data-a="m-ok"]');
  await page.waitForSelector(".modal", { state: "detached" });
  await page.fill("#f-med-q", "Zz Test");
  await page.waitForTimeout(300);
  ok("add medicine: saved as Ayurvedic", (await page.locator("tbody tr td[data-l=System]").first().textContent()).trim() === "Ayurvedic");
  ok("add medicine: the Medicines table shows the words typed for 'Other' as the type", (await page.locator("tbody tr td[data-l=Type]").first().textContent()).trim() === "Herbal Powder");
  const filterTypes = await page.locator("#f-med-type option").allTextContents();
  ok("medicines: 'Other' is the last type of the filter too", filterTypes[filterTypes.length - 1] === "Other", filterTypes);


  // ---------------- New Bill: pickers
  await go(page, "new-bill");
  await page.click("#nb-med");
  await page.waitForSelector(".combo-list");
  let opt = await page.locator(".combo-list .opt:not(.opt-add)").first().innerText();
  ok("new bill picker: option shows 'Medicine name, Company' and a system tag", /,\s*\S/.test(opt.split("\n")[0]) && /(Homeopathic|Ayurvedic|Allopathic)/.test(opt), opt);
  await page.fill("#nb-med", "arnica democo");
  await page.waitForTimeout(200);
  const arnica = await page.locator(".combo-list .opt:not(.opt-add)").allInnerTexts();
  ok("new bill picker: typing 'arnica democo' (name + company) finds both Arnica potencies", arnica.length === 2 && arnica.every(t => t.includes("Arnica") && t.includes("DemoCo")), arnica);
  await page.click('.sys-filter button[data-s="Allopathic"]');
  await page.waitForSelector(".combo-list");
  ok("new bill picker: the system filter works together with the typed text", (await page.locator(".combo-list .opt:not(.opt-add)").count()) === 0);
  await page.fill("#nb-med", "");
  await page.waitForTimeout(200);
  const allo = await page.locator(".combo-list .opt:not(.opt-add)").allInnerTexts();
  ok("new bill picker: Allopathic filter lists only Allopathic medicines", allo.length > 0 && allo.every(t => t.includes("Allopathic")), allo);
  await page.fill("#nb-med", "Nothing like this 123");
  await page.waitForTimeout(200);
  const addLabel = await page.locator(".combo-list .opt-add").innerText();
  ok("new bill picker: unknown text offers '+ Add new medicine' with the typed name", addLabel.includes("+ Add new medicine") && addLabel.includes("Nothing like this 123"), addLabel);
  await page.click(".combo-list .opt-add");
  await page.waitForSelector("#m-name");
  ok("new bill: the add form opens with the typed name filled in", (await page.inputValue("#m-name")) === "Nothing like this 123");
  ok("new bill: ...and the active system filter (Allopathic) is preselected", (await page.inputValue("#m-system")) === "Allopathic");
  await page.click('[data-a="close"]');
  await page.waitForTimeout(200);

  // ---------------- mixed cart: Homeopathic + Ayurvedic + Allopathic
  await page.fill("#nb-patient", "Test Patient");
  const addLine = async (sysButton, typed) => {
    await page.click(`.sys-filter button[data-s="${sysButton}"]`).catch(() => {});
    await page.fill("#nb-med", typed);
    await page.waitForSelector(".combo-list .opt:not(.opt-add):not(.off)");
    await page.locator(".combo-list .opt:not(.opt-add):not(.off)").first().click();
    await page.fill("#nb-qty", "1");
    await page.click('[data-a="bill-add"]');
    await page.waitForTimeout(250);
  };
  await addLine("Homeopathic", "Belladonna");
  ok("cart: one system -> no split notice", (await page.locator("#nb-split").count()) === 0);
  await addLine("Allopathic", "Paracetamol");
  const note2 = await page.locator("#nb-split b").first().innerText();
  ok("cart: 2 systems -> 'This cart will make 2 bills: Homeopathic (1 item) and Pharmacy (1 item).'", note2 === "This cart will make 2 bills: Homeopathic (1 item) and Pharmacy (1 item).", note2);
  await addLine("Ayurvedic", "Ashwagandha");
  await addLine("Homeopathic", "Sulphur");
  const note3 = await page.locator("#nb-split b").first().innerText();
  ok("cart: 3 systems message", note3 === "This cart will make 3 bills: Homeopathic (2 items), Ayurvedic (1 item) and Pharmacy (1 item).", note3);
  ok("cart: split box lists the store name of each bill", (await page.locator("#nb-split .row").allInnerTexts()).join("|").includes(NAMES.p) );

  // draft preview first (nothing saved)
  const billsBefore = (await api("GET", "/api/bills/?limit=1")).data.count;
  const nextNo = {};  // each store has its own bill numbers: the next one is the newest bill of that store, plus one
  for (const s of ["Homeopathic", "Ayurvedic", "Allopathic", "Electrohomeopathic"]) nextNo[s] = (await api("GET", "/api/bills/?system=" + s + "&limit=1")).data.bills[0].no + 1;
  await page.click('[data-a="bill-view"]:not([data-print])');
  await page.waitForSelector(".paper");
  ok("draft preview: one paper per system (3)", (await page.locator("#main .paper").count()) === 3);
  const draftStores = await page.locator("#main .paper .cn").allTextContents();
  ok("draft preview: each paper under its own store name", JSON.stringify(draftStores) === JSON.stringify([NAMES.h, NAMES.a, NAMES.p]), draftStores);
  ok("draft preview: saved nothing", (await api("GET", "/api/bills/?limit=1")).data.count === billsBefore);
  await page.click('.head [data-a="bill-save"]');
  await page.waitForSelector(".modal");
  const modalText = await page.locator(".modal").innerText();
  ok("save asks first: 'Save 3 bills?' with the split message", modalText.includes("Save 3 bills?") && modalText.includes("This cart will make 3 bills: Homeopathic (2 items), Ayurvedic (1 item) and Pharmacy (1 item)."), modalText);
  ok("save asks first: nothing saved yet", (await api("GET", "/api/bills/?limit=1")).data.count === billsBefore);
  await page.click('.modal [data-a="m-ok"]');
  await page.waitForFunction(() => (document.querySelector(".head") || {}).innerText && document.querySelector(".head").innerText.includes("bills from one cart"));
  const after = (await api("GET", "/api/bills/?limit=3")).data;
  ok("saved: exactly 3 new bills", after.count === billsBefore + 3, after.count - billsBefore);
  const got = Object.fromEntries(after.bills.map(b => [b.system, b.no]));
  ok("saved: each bill got the next number of its OWN store", got.Homeopathic === nextNo.Homeopathic && got.Ayurvedic === nextNo.Ayurvedic && got.Allopathic === nextNo.Allopathic, [got, nextNo]);
  const heading = await page.locator(".head h1").first().innerText();
  ok("saved: the heading names every bill with its store", heading === `Homeopathic #${got.Homeopathic}, Ayurvedic #${got.Ayurvedic}, Pharmacy #${got.Allopathic}`, heading);
  const barTitles = await page.locator(".bill-bar b").allTextContents();
  ok("saved: the bar above each bill says store and number", JSON.stringify(barTitles) === JSON.stringify([`Homeopathic #${got.Homeopathic}`, `Ayurvedic #${got.Ayurvedic}`, `Pharmacy #${got.Allopathic}`]), barTitles);
  const billNoLines = await page.locator("#main .paper .meta div:first-child").allTextContents();
  ok("saved: the printed bill says 'Bill No: Pharmacy #N' (store beside its number)", billNoLines[2] === `Bill No: Pharmacy #${got.Allopathic}`, billNoLines);
  ok("saved: group view shows 3 papers and a bar per bill", (await page.locator("#main .paper").count()) === 3 && (await page.locator(".bill-bar").count()) === 3);
  const savedStores = await page.locator("#main .paper .cn").allTextContents();
  ok("saved: papers under the three store names", JSON.stringify(savedStores) === JSON.stringify([NAMES.h, NAMES.a, NAMES.p]), savedStores);
  ok("saved: each bill has its own Cancel button for the Owner", (await page.locator('.bill-bar [data-a="cancel-ask"]').count()) === 3);
  ok("saved: header says it is 3 bills from one cart", (await page.locator(".head").first().innerText()).includes("3 bills from one cart"));

  // printing: one Print click prints each bill on its own A5 page
  await page.evaluate(() => { window.__prints = 0; });
  await page.click('.head [data-a="print"]');
  await page.waitForTimeout(400);
  ok("print: one click calls print once", (await page.evaluate(() => window.__prints)) === 1);
  const frames = await page.locator("#print-root .pr-frame").count();
  ok("print: one frame per bill (3), each with its own bill", frames === 3 && (await page.locator("#print-root .pr-frame .paper").count()) === 3, frames);
  await page.emulateMedia({ media: "print" });
  const pdf = await page.pdf({ preferCSSPageSize: true });
  const pages = (pdf.toString("latin1").match(/\/Type\s*\/Page[^s]/g) || []).length;
  ok("print: the PDF has exactly 3 pages (one per bill)", pages === 3, pages);
  const size = (pdf.toString("latin1").match(/\/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]/) || []).slice(1).map(Number);
  ok("print: pages are A5 (148 x 210 mm)", size.length === 2 && Math.abs(size[0] - 419.5) < 2 && Math.abs(size[1] - 595.3) < 2, size);
  await page.emulateMedia({ media: "screen" });

  // cancel one bill of the cart: only that one
  const grp = (await api("GET", "/api/bills/?limit=3")).data.bills;
  const firstBar = page.locator(".bill-bar").first();
  await firstBar.locator('[data-a="cancel-ask"]').click();
  await page.waitForSelector("#m-reason");
  await page.click('.modal [data-a="m-ok"]');
  await page.waitForTimeout(500);
  const afterCancel = (await api("GET", "/api/bills/?limit=3")).data.bills;
  const statuses = afterCancel.map(b => b.status).sort();
  ok("cancel works per bill: 1 cancelled, 2 still paid", JSON.stringify(statuses) === JSON.stringify(["cancelled", "paid", "paid"]), statuses);

  // single-system bill still looks like before (no group bar)
  await go(page, "new-bill");
  await page.fill("#nb-patient", "Single Cart");
  await addLine("Homeopathic", "Nux");
  await page.click('[data-a="bill-view"]:not([data-print])');
  await page.waitForSelector(".paper");
  ok("single-system cart: one paper, no bar, no split note", (await page.locator("#main .paper").count()) === 1 && (await page.locator(".bill-bar").count()) === 0);
  await page.click('.head [data-a="bill-save"]');
  await page.waitForSelector("#main .paper");
  await page.waitForTimeout(400);
  ok("single-system cart: saved without a confirm window", (await page.locator(".modal").count()) === 0 && /^(Homeopathic|Ayurvedic|Pharmacy|Electrohomeopathic) #\d+$/.test(await page.locator(".head h1").first().innerText()));

  // the fourth store: Electrohomeopathic
  await go(page, "new-bill");
  await page.fill("#nb-patient", "Electro Cart");
  await addLine("Electrohomeopathic", "Spagyric");
  await page.click('[data-a="bill-view"]:not([data-print])');
  await page.waitForSelector(".paper");
  await page.click('.head [data-a="bill-save"]');
  await page.waitForFunction(() => /^Electrohomeopathic #\d+$/.test((document.querySelector(".head h1") || {}).textContent || ""));
  ok("fourth store: Electrohomeopathic bill is saved under its own store name and number", (await page.locator("#main .paper .cn").first().textContent()) === NAMES.e
     && (await page.locator(".head h1").first().innerText()) === `Electrohomeopathic #${nextNo.Electrohomeopathic}`);

  // ---------------- Bills History
  await go(page, "bills");
  await page.waitForSelector(".sys-filter");
  ok("bills history: has the system filter buttons", (await page.locator(".sys-filter button").count()) === 5);
  await page.click('.sys-filter button[data-s="Allopathic"]');
  await page.waitForTimeout(900);
  await page.fill("#f-bills-q", "Test Patient");
  await page.waitForTimeout(1200);
  // the Store column shows the system as a tag; the store name of the bill is its tooltip
  const sysTags = (sel) => page.locator(sel).evaluateAll((els) => els.map((e) => [e.textContent.trim(), e.title]));
  const stores = await sysTags("#main tbody tr td:nth-child(4) .sys-tag");
  ok("bills history: Store column shows the system, and the store name as its tooltip", stores.length > 0 && stores.every(([text, title]) => text === "Allopathic" && title === NAMES.p), stores);
  ok("bills history: header has a Store column", (await page.locator("thead th", { hasText: "Store" }).count()) >= 1);
  await page.click('.sys-filter button[data-s="All"]');
  await page.waitForTimeout(1200);
  const allStores = await sysTags("#main tbody tr td:nth-child(4) .sys-tag");
  ok("bills history: All shows bills of 3 systems for this patient", new Set(allStores.map(([text]) => text)).size === 3, allStores);
  // a bill is found by the name it is shown with
  const wanted = `Pharmacy #${got.Allopathic}`;
  await page.fill("#f-bills-q", wanted);
  await page.waitForTimeout(1300);
  const found = await page.locator("#main tbody tr td:first-child b").allTextContents();
  ok("bills history: searching 'Pharmacy #N' finds exactly that bill", found.length === 1 && found[0] === wanted, found);
  ok("bills history: the number column shows the store beside the number", (await page.locator("#main tbody tr td:first-child b").first().textContent()) === wanted);

  // ---------------- Reports
  await go(page, "reports");
  await page.waitForSelector("text=Sales by store");
  const rowsOf = () => page.locator("h2:has-text('Sales by store') >> xpath=../.. >> tbody tr").count();
  const inr = (n) => "₹" + Math.round(n).toLocaleString("en-IN");  // the same way the screens write money
  ok("reports: 'Sales by store' has one row per system", (await rowsOf()) === 4, await rowsOf());
  ok("reports: store filter All stores | Homeopathic | Ayurvedic | Pharmacy | Electrohomeopathic",
     JSON.stringify(await page.locator(".sys-filter button").allTextContents()) === JSON.stringify(["All stores", "Homeopathic", "Ayurvedic", "Pharmacy", "Electrohomeopathic"]));
  const allSales = (await api("GET", "/api/reports/sales/")).data;
  const pharmacySales = (await api("GET", "/api/reports/sales/?system=Allopathic")).data;
  await page.click('.sys-filter button[data-s="Allopathic"]');
  await page.waitForFunction(() => document.querySelectorAll("h2").length && [...document.querySelectorAll("h2")].some(h => h.textContent === "Sales by store")
    && document.querySelectorAll("h2:not(:empty)").length > 0 && document.querySelector(".sys-filter button.on").dataset.s === "Allopathic");
  await page.waitForTimeout(900);
  ok("reports: Pharmacy chosen -> 'Sales by store' shows only the Pharmacy row", (await rowsOf()) === 1, await rowsOf());
  const cardTexts = await page.locator(".cards .card .n").allTextContents();
  ok("reports: Pharmacy chosen -> the Sales card is the Pharmacy's total, not the total of all stores", cardTexts[0] === inr(pharmacySales.sales) && cardTexts[0] !== inr(allSales.sales), [cardTexts, pharmacySales.sales, allSales.sales]);
  await page.click('#main [data-a="rtab"][data-t="Stock"]');
  await page.waitForTimeout(400);
  const stockSystems = await page.locator("#main tbody tr td:nth-child(2) .sys-tag").allTextContents();
  ok("reports: the Stock report follows the chosen store", stockSystems.length > 0 && stockSystems.every(t => t === "Allopathic"), stockSystems);
  await page.click('#main [data-a="rtab"][data-t="Dealer Dues"]');
  await page.waitForTimeout(400);
  ok("reports: Dealer Dues has no store filter (dealers belong to no store)", (await page.locator(".sys-filter").count()) === 0 && (await page.locator("text=Dealer dues are for all stores together.").count()) === 1);
  await page.click('#main [data-a="rtab"][data-t="Sales"]');
  await page.waitForTimeout(500);
  await page.click('.sys-filter button[data-s="All"]');
  await page.waitForTimeout(1200);
  ok("reports: All stores again -> four rows", (await rowsOf()) === 4, await rowsOf());

  // ---------------- Dashboard: the same filter
  await go(page, "dashboard");
  await page.waitForSelector("h2:has-text('Sales by store')");
  await page.waitForTimeout(800);
  const dashRows = () => page.locator("h2:has-text('Sales by store') >> xpath=../.. >> tbody tr").count();
  ok("dashboard: store filter is there and All stores lists every store", (await page.locator(".sys-filter button").count()) === 5 && (await dashRows()) === 4, await dashRows());
  const allOv = (await api("GET", "/api/reports/overview/")).data;
  const pharmacyOv = (await api("GET", "/api/reports/overview/?system=Allopathic")).data;
  const cardsAll = await page.locator(".cards .card .n").allTextContents();
  ok("dashboard: All stores -> Today's sales is the total of all stores", cardsAll[0] === inr(allOv.todaySales), [cardsAll[0], allOv.todaySales]);
  await page.click('.sys-filter button[data-s="Allopathic"]');
  await page.waitForTimeout(1500);
  const cardsOne = await page.locator(".cards .card .n").allTextContents();
  ok("dashboard: Pharmacy chosen -> Today's sales and This month are the Pharmacy's own", cardsOne[0] === inr(pharmacyOv.todaySales) && cardsOne[1] === inr(pharmacyOv.monthSales), [cardsOne.slice(0, 2), pharmacyOv.todaySales, pharmacyOv.monthSales]);
  ok("dashboard: Pharmacy chosen -> only the Pharmacy row", (await dashRows()) === 1, await dashRows());
  ok("dashboard: the menu badge of cancel requests still counts all stores", (await api("GET", "/api/reports/overview/")).data.cancelRequests === allOv.cancelRequests);
  await page.click('.sys-filter button[data-s="All"]');
  await page.waitForTimeout(1500);
  ok("dashboard: All stores again -> four rows", (await dashRows()) === 4, await dashRows());

  // ---------------- Settings: the details of each store
  await go(page, "users");
  ok("settings: a block for each of the four stores", (await page.locator(".store-box").count()) === 4);
  ok("settings: every block has name, licence, GSTIN, phone, address and footer boxes", (await page.locator("#c-name-allopathic, #c-lic-allopathic, #c-gst-allopathic, #c-phone-allopathic, #c-addr-allopathic, #c-foot-allopathic").count()) === 6);
  const nextShown = await page.locator("#c-next-allopathic").evaluate((e) => [e.tagName, e.textContent.trim()]);
  const nextFromServer = (await api("GET", "/api/store/")).data.stores[2].nextNumber;
  ok("settings: 'Next bill number' of the Pharmacy is shown as plain text (not a box) and matches the server", nextShown[0] === "B" && nextShown[1] === `Pharmacy #${nextFromServer}`, [nextShown, nextFromServer]);
  ok("settings: every store block shows its own next bill number", (await page.locator(".store-box .next-no").count()) === 4);
  await page.fill("#c-name-allopathic", "Sample Chemist Shop");
  await page.fill("#c-lic-allopathic", "SAMPLE-LIC-0001");
  await page.fill("#c-gst-allopathic", "27bbbbb1111b1z6");  // small letters: tidied to capitals
  await page.fill("#c-addr-allopathic", "Sample Lane");
  await page.fill("#c-phone-allopathic", "");               // no phone: the bill must print no "Ph:" and not the main store's phone
  await page.fill("#c-foot-allopathic", "Sample footer line");
  await page.click('form[data-form=clinic] button[type=submit]');
  await page.waitForTimeout(600);
  await go(page, "new-bill");
  await page.fill("#nb-patient", "Rename Check");
  await addLine("Allopathic", "ORS");
  await page.click('[data-a="bill-view"]:not([data-print])');
  await page.waitForSelector(".paper");
  ok("settings: the new Allopathic store name is on the next bill", (await page.locator("#main .paper .cn").first().textContent()) === "Sample Chemist Shop");
  const paperAddr = await page.locator("#main .paper .addr").allTextContents();
  ok("settings: that bill shows its address, licence number, GSTIN and footer", paperAddr.includes("Sample Lane") && paperAddr.includes("Licence No.: SAMPLE-LIC-0001")
     && paperAddr.includes("GSTIN: 27BBBBB1111B1Z6") && paperAddr.includes("Sample footer line"), paperAddr);
  ok("settings: with no phone of its own, no 'Ph:' is printed and the main store's phone is not borrowed", !paperAddr.some(t => t.includes("Ph:")) && !paperAddr.some(t => t.includes(ORIGINAL.clinic.phone) && ORIGINAL.clinic.phone), paperAddr);
  await page.click('.head [data-a="bill-save"]');
  await page.waitForSelector(".head h1");
  await page.waitForTimeout(400);
  const lastBill = (await api("GET", "/api/bills/?limit=1")).data.bills[0];
  ok("settings: the bill is saved under that name, address and licence number", lastBill.store === "Sample Chemist Shop" && lastBill.system === "Allopathic"
     && lastBill.storeAddress === "Sample Lane" && lastBill.storeLicence === "SAMPLE-LIC-0001" && lastBill.storeGstin === "27BBBBB1111B1Z6"
     && lastBill.storeFooter === "Sample footer line" && lastBill.storePhone === "", lastBill);
  await go(page, "users");  // the next number of the Pharmacy went up by one when that bill was saved
  await page.waitForTimeout(800);
  ok("settings: the Pharmacy's next bill number went up by one after its bill was saved", (await page.locator("#c-next-allopathic").textContent()).trim() === `Pharmacy #${nextFromServer + 1}`,
     [await page.locator("#c-next-allopathic").textContent(), nextFromServer]);
  // put every store's details back as they were
  await api("PATCH", "/api/store/", { clinic: ORIGINAL.clinic, stores: ORIGINAL.stores.slice(1).map(s => ({ system: s.system, name: s.name, phone: s.phone, address: s.address, licence: s.licence, gstin: s.gstin, footer: s.footer })) });
  const oldBill = (await api("GET", `/api/bills/${lastBill.id}/`)).data.bill;
  ok("settings: changing a store later does not change the saved bill", oldBill.store === "Sample Chemist Shop" && oldBill.storeLicence === "SAMPLE-LIC-0001" && oldBill.storeGstin === "27BBBBB1111B1Z6" && oldBill.storeFooter === "Sample footer line", [oldBill.store, oldBill.storeLicence]);

  ok("no JavaScript errors on the way", errors.length === 0, errors);
  await ctx.close();

  // ---------------- Receptionist
  const ctx2 = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
  const p2 = await ctx2.newPage();
  const errors2 = [];
  p2.on("pageerror", e => errors2.push(e.message));
  await p2.addInitScript(() => { window.print = () => {}; });
  await login(p2, STAFF);
  await p2.click('#nav [data-go=medicines]');
  await p2.waitForSelector(".sys-filter");
  ok("receptionist: sees the filter buttons and can add a medicine", (await p2.locator('[data-a="med-add"]').count()) >= 1);
  ok("receptionist: no Edit / Delete buttons", (await p2.locator('[data-a="med-edit"], [data-a="med-del"]').count()) === 0);
  await p2.click('#nav [data-go=new-bill]');
  await p2.waitForSelector("#nb-med");
  await p2.fill("#nb-patient", "Staff Mixed Cart");
  const add2 = async (sysButton, typed) => {
    await p2.click(`.sys-filter button[data-s="${sysButton}"]`);
    await p2.fill("#nb-med", typed);
    await p2.waitForSelector(".combo-list .opt:not(.opt-add):not(.off)");
    await p2.locator(".combo-list .opt:not(.opt-add):not(.off)").first().click();
    await p2.fill("#nb-qty", "1");
    await p2.click('[data-a="bill-add"]');
    await p2.waitForTimeout(250);
  };
  await add2("Homeopathic", "Rhus");
  await add2("Ayurvedic", "Tulsi");
  await p2.click('[data-a="bill-save"]');
  await p2.waitForSelector(".modal");
  await p2.click('.modal [data-a="m-ok"]');
  await p2.waitForSelector('.note.row [data-a="preview"][data-group="1"]');
  const banner = await p2.locator(".note.row b").first().innerText();
  ok("receptionist: banner says 2 bills were saved", /^2 bills saved for Staff Mixed Cart: Homeopathic #\d+, Ayurvedic #\d+\. Stock updated\.$/.test(banner), banner);
  await p2.click('.note.row [data-a="preview"][data-group="1"]');
  await p2.waitForSelector(".bill-bar");
  ok("receptionist: a mixed cart makes 2 bills too", (await p2.locator("#main .paper").count()) === 2);
  ok("receptionist: she can ask to cancel each bill", (await p2.locator('.bill-bar [data-a="cancel-ask"]').count()) === 2);
  await p2.evaluate(() => { window.__prints = 0; window.print = () => { window.__prints++; }; });
  await p2.click('.head [data-a="print"]');
  await p2.waitForTimeout(400);
  await p2.emulateMedia({ media: "print" });
  const pdf2 = await p2.pdf({ preferCSSPageSize: true });
  const pages2 = (pdf2.toString("latin1").match(/\/Type\s*\/Page[^s]/g) || []).length;
  ok("receptionist: Print all gives 2 pages", pages2 === 2 && (await p2.evaluate(() => window.__prints)) === 1, pages2);
  await p2.emulateMedia({ media: "screen" });
  const staffBills = await p2.evaluate(async () => (await (await fetch("/api/bills/?limit=2", { credentials: "same-origin" })).json()).bills);
  ok("receptionist: the bill answers carry no buy price", JSON.stringify(staffBills).indexOf('"buy"') === -1);
  ok("receptionist: no JavaScript errors", errors2.length === 0, errors2);
  await ctx2.close();

  await browser.close();
  console.log(out.join("\n"));
  const failed = out.some(l => l.startsWith("FAIL"));
  console.log(failed ? "RESULT: FAILED" : "RESULT: all passed");
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error("ERROR", e.message); console.log(out.join("\n")); process.exit(1); });
