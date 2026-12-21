/*
 * DEV-ONLY check, run by hand (it is not part of `manage.py test`). See docs/HANDOVER_CHECKLIST.md.
 *
 * It opens every screen of a DEMO copy of the app in a real Edge browser, at five widths (1920, 1536, 1366, 1024 and a phone), and measures
 * the layout instead of trusting the eye:
 *   - in every row of controls (inputs, dropdowns, buttons, filter chips) the boxes have the same top edge and the same height;
 *   - the labels of the fields of one row sit on one line (the same top edge);
 *   - the action buttons of a table row sit on one line, and no word or number in a table cell is broken in the middle;
 *   - nothing makes the page scroll sideways, and no table or box is wider than the space it has.
 * It can also save a screenshot of every screen (--shots <folder>) and the PDF of a printed bill.
 *
 * It only reads: it makes one test bill-less visit of each screen (it opens windows and closes them, it saves nothing).
 * It still refuses to run unless the server is the public-demo kind (DEMO_MODE on, fake data).
 *
 *   cd tools && npm install
 *   LAYOUT_PASSWORD=<the demo password> node layout_check.js http://127.0.0.1:8000 [--shots ..\\some-folder] [--widths 1366,390]
 */
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright-core");

const args = process.argv.slice(2);
const BASE = (args.find((a) => /^https?:/.test(a)) || "http://127.0.0.1:8000").replace(/\/$/, "");
const optionOf = (name) => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : null; };
const SHOTS = optionOf("--shots");
const WIDTHS = (optionOf("--widths") || "1920,1536,1366,1024,390").split(",").map(Number);
const PASSWORD = process.env.LAYOUT_PASSWORD || "";
const OWNER = process.env.LAYOUT_USERNAME || "demo.owner";
const STAFF = process.env.LAYOUT_STAFF_USERNAME || "demo.staff";
const HEIGHT = { 1920: 1080, 1536: 864, 1366: 768, 1024: 768, 390: 844 };

const issues = [];
let screens = 0;

// ---- the measuring, run inside the page ----
function measure() {
  const out = [];
  const visible = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none"; };
  const label = (e) => { // a short name for a control, for the message
    const f = e.closest(".f");
    const t = f && f.querySelector(":scope > span") ? f.querySelector(":scope > span").textContent.trim() : (e.textContent || e.placeholder || e.id || e.tagName).trim();
    return t.slice(0, 28);
  };
  const ROWS = ".fgrid,.filters,.row,.head,.modal-f,.fline,.store-grid,.paper-pick";
  const roots = [...document.querySelectorAll("#main, #modal-host, #root .auth-card")];
  const controls = [];
  for (const root of roots) {
    for (const e of root.querySelectorAll(".in:not(textarea), .btn, .tabs")) {
      if (!visible(e)) continue;
      if (e.closest("td,th,.opt,.combo-list,.pager,.acts,.otp,.pw-eye,.bill-bar,.paper,.demo-box,.cards,.swatches,.menu")) continue;
      if (e.classList.contains("sm") || e.classList.contains("block")) continue;
      if (e.closest(".tabs") && !e.classList.contains("tabs")) continue;
      controls.push(e);
    }
  }
  const rect = (e) => e.getBoundingClientRect();
  // two controls are "in a row" when their nearest common ancestor is a row container and they overlap vertically
  const commonRow = (a, b) => {
    let p = a.parentElement;
    while (p && !p.contains(b)) p = p.parentElement;
    return p && p.matches(ROWS) ? p : null;
  };
  const seen = new Set();
  for (let i = 0; i < controls.length; i++) {
    for (let j = i + 1; j < controls.length; j++) {
      const a = controls[i], b = controls[j];
      if (a.contains(b) || b.contains(a)) continue;
      const ra = rect(a), rb = rect(b);
      const overlap = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
      if (overlap < 0.4 * Math.min(ra.height, rb.height)) continue;
      const row = commonRow(a, b);
      if (!row) continue;
      const key = i + "-" + j;
      if (seen.has(key)) continue;
      seen.add(key);
      if (Math.abs(ra.height - rb.height) > 1) out.push(`different heights in one row: "${label(a)}" ${Math.round(ra.height)}px and "${label(b)}" ${Math.round(rb.height)}px`);
      else if (Math.abs(ra.top - rb.top) > 1) out.push(`boxes not level in one row: "${label(a)}" and "${label(b)}" differ by ${Math.round(Math.abs(ra.top - rb.top))}px`);
    }
  }
  // the labels of the fields of one row are on one line
  for (const row of document.querySelectorAll(".fgrid, .row, .store-grid")) {
    if (!visible(row) || row.closest("td,.paper")) continue;
    const fields = [...row.children].filter((c) => c.classList.contains("f") && visible(c) && c.querySelector(":scope > span"));
    for (let i = 0; i < fields.length; i++) {
      for (let j = i + 1; j < fields.length; j++) {
        const sa = fields[i].querySelector(":scope > span").getBoundingClientRect(), sb = fields[j].querySelector(":scope > span").getBoundingClientRect();
        const overlap = Math.min(fields[i].getBoundingClientRect().bottom, fields[j].getBoundingClientRect().bottom) - Math.max(fields[i].getBoundingClientRect().top, fields[j].getBoundingClientRect().top);
        if (overlap <= 0) continue; // another line of the grid
        if (Math.abs(sa.top - sb.top) > 1) out.push(`labels not on one line: "${fields[i].querySelector(":scope > span").textContent.trim().slice(0, 24)}" and "${fields[j].querySelector(":scope > span").textContent.trim().slice(0, 24)}"`);
      }
    }
  }
  // a label that wraps breaks the line of its row
  for (const span of document.querySelectorAll(".f > span:not(.pw)")) {
    if (!visible(span) || span.closest(".paper,td")) continue;
    const lh = parseFloat(getComputedStyle(span).lineHeight) || 20;
    if (span.getBoundingClientRect().height > lh * 1.6) out.push(`a label wraps onto two lines: "${span.textContent.trim().slice(0, 40)}"`);
  }
  // tables: the heading and the cells of a column are aligned the same way, and numbers are on the right
  for (const table of document.querySelectorAll("#main table, #modal-host table")) {
    if (!visible(table) || table.closest(".paper")) continue;
    const head = table.querySelector("thead tr");
    if (!head || getComputedStyle(head.parentElement).display === "none") continue; // phone: the table is a list of cards
    const ths = [...head.children];
    const rows = [...table.querySelectorAll("tbody tr")].filter((tr) => [...tr.children].every((td) => td.colSpan <= 1) && tr.children.length === ths.length);
    const side = (e) => { const a = getComputedStyle(e).textAlign; return a === "end" || a === "right" ? "right" : a === "center" ? "center" : "left"; };
    ths.forEach((th, i) => {
      if (!rows.length) return;
      const cells = rows.map((tr) => tr.children[i]);
      const sides = new Set(cells.map(side));
      if (sides.size > 1) out.push(`table column "${th.textContent.trim().slice(0, 20)}": its cells are not all aligned the same way`);
      else if (side(th) !== [...sides][0]) out.push(`table column "${th.textContent.trim().slice(0, 20)}": heading is on the ${side(th)}, its cells on the ${[...sides][0]}`);
      const texts = cells.map((c) => c.textContent.trim()).filter(Boolean);
      if (texts.length && texts.every((t) => /^[₹\d.,\s%-]+$/.test(t)) && [...sides][0] !== "right") out.push(`table column "${th.textContent.trim().slice(0, 20)}": numbers are not on the right`);
    });
  }
  // the action buttons of a row (Batches, Edit, Delete ...) are on ONE line and fit inside their cell
  for (const acts of document.querySelectorAll("#main .acts, #modal-host .acts")) {
    if (!visible(acts)) continue;
    const buttons = [...acts.querySelectorAll(".btn")].filter(visible);
    if (buttons.length < 2) continue;
    const tops = buttons.map((b) => Math.round(b.getBoundingClientRect().top));
    const names = buttons.map((b) => b.textContent.trim()).join(" / ").slice(0, 50);
    if (Math.max(...tops) - Math.min(...tops) > 1) out.push(`the action buttons wrap onto two lines: ${names}`);
    else if (acts.scrollWidth > acts.clientWidth + 1) out.push(`the action buttons are wider than their cell: ${names}`);
  }
  // no word or number in a table cell is broken in the middle ("210.0" then "0", "Capsul" then "e"): a text may only wrap between words
  const wordsReported = new Set();
  for (const cell of document.querySelectorAll("#main td, #main th, #modal-host td, #modal-host th")) {
    if (!visible(cell) || cell.closest(".paper")) continue;
    const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const parent = node.parentElement;
      if (!parent || !visible(parent)) continue;
      for (const found of node.textContent.matchAll(/\S+/g)) {
        if (found[0].length > 24) continue; // one "word" longer than this cannot fit a narrow card or column, so it is cut as a last resort
        const range = document.createRange();
        range.setStart(node, found.index);
        range.setEnd(node, found.index + found[0].length);
        const tops = [...range.getClientRects()].filter((r) => r.width > 0).map((r) => Math.round(r.top));
        if (tops.length > 1 && Math.max(...tops) - Math.min(...tops) > 3 && !wordsReported.has(found[0])) {
          wordsReported.add(found[0]);
          const th = cell.closest("table").querySelectorAll("thead th")[cell.cellIndex];
          out.push(`a word breaks in the middle in a table cell: "${found[0].slice(0, 30)}" (column ${th ? '"' + th.textContent.trim().slice(0, 20) + '"' : cell.cellIndex})`);
        }
      }
    }
  }
  // nothing sideways
  const doc = document.documentElement;
  if (doc.scrollWidth > window.innerWidth + 1) out.push(`the page scrolls sideways (${doc.scrollWidth}px wide in a ${window.innerWidth}px window)`);
  for (const e of document.querySelectorAll("#main *, #modal-host *, #root .auth-card *")) {
    if (e.closest(".paper, .pr-frame, #print-root, .combo-list, .toasts")) continue;
    const r = e.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (r.right > window.innerWidth + 1 && !e.closest(".scroll")) { out.push(`something sticks out of the window on the right: <${e.tagName.toLowerCase()}> ${(e.className || "").toString().slice(0, 30)}`); break; }
  }
  for (const e of document.querySelectorAll("#main .scroll, #modal-host .scroll")) {
    if (e.closest(".paper")) continue;
    if (e.scrollWidth > e.clientWidth + 1 && visible(e)) out.push(`a table is wider than its box and scrolls sideways (${e.scrollWidth}px in ${e.clientWidth}px)`);
  }
  return [...new Set(out)];
}

async function check(page, name, width) {
  await page.waitForTimeout(350);
  const found = await page.evaluate(measure);
  screens++;
  for (const f of found) issues.push(`${name} @${width}: ${f}`);
  if (SHOTS) {
    const dir = path.join(SHOTS, String(width));
    fs.mkdirSync(dir, { recursive: true });
    await page.screenshot({ path: path.join(dir, name + ".png"), fullPage: true });
  }
}

const jsClick = (page, selector) => page.evaluate((s) => { const e = document.querySelector(s); if (e) { e.click(); return true; } return false; }, selector);

async function login(page, user) {
  await page.goto(BASE + "/");
  await page.waitForSelector("#lg-user");
  await page.fill("#lg-user", user);
  await page.fill("#lg-pass", PASSWORD);
  await page.click("button[type=submit]");
  await page.waitForSelector("#nav");
  await page.waitForTimeout(500);
}
const go = async (page, view) => { await jsClick(page, `#nav [data-go="${view}"]`); await page.waitForTimeout(700); };
const closeModal = async (page) => { await jsClick(page, '.modal [data-a="close"]'); await page.waitForTimeout(200); };

async function ownerScreens(page, width) {
  await go(page, "dashboard"); await check(page, "01-dashboard", width);
  await go(page, "new-bill");
  await check(page, "02-new-bill-empty", width);
  await page.fill("#nb-patient", "Layout Check");
  for (const [sys, text] of [["Homeopathic", "Belladonna"], ["Allopathic", "Paracetamol"]]) {
    await jsClick(page, `.sys-filter button[data-s="${sys}"]`);
    await page.fill("#nb-med", text);
    await page.waitForSelector(".combo-list .opt:not(.opt-add):not(.off)");
    await page.locator(".combo-list .opt:not(.opt-add):not(.off)").first().click();
    await jsClick(page, '[data-a="bill-add"]');
    await page.waitForTimeout(250);
  }
  await page.click("#nb-med"); await page.fill("#nb-med", "a"); await page.waitForTimeout(300);
  await check(page, "03-new-bill-picker-open", width);
  await page.keyboard.press("Escape");
  await check(page, "04-new-bill-two-systems-cart", width);
  await jsClick(page, '[data-a="bill-view"]:not([data-print])'); await page.waitForSelector(".paper");
  await check(page, "05-bill-preview-draft-two-bills", width);
  await go(page, "stock-in"); await check(page, "06-stock-in", width);
  await page.click("#si-med"); await page.waitForTimeout(300); await check(page, "07-stock-in-picker-open", width);
  await page.keyboard.press("Escape");
  await jsClick(page, '[data-a="dealer-add"]'); await page.waitForSelector(".modal"); await check(page, "08-add-dealer", width); await closeModal(page);
  await go(page, "medicines"); await check(page, "09-medicines-list", width);
  await jsClick(page, '[data-a="med-add"]'); await page.waitForSelector("#m-name"); await check(page, "10-add-medicine", width);
  const hasOther = (await page.locator("#m-type").count()) === 1;
  if (hasOther) { await page.selectOption("#m-type", "Other").catch(() => {}); await page.waitForTimeout(200); await check(page, "11-add-medicine-type-other", width); }
  await closeModal(page);
  await jsClick(page, '[data-a="med-edit"]'); await page.waitForSelector("#m-name"); await check(page, "12-edit-medicine", width); await closeModal(page);
  await jsClick(page, '[data-a="import-open"]'); await page.waitForSelector(".modal"); await check(page, "13-import", width); await closeModal(page);
  await jsClick(page, '[data-a="batches"]'); await page.waitForSelector(".modal"); await check(page, "14-medicine-batches", width); await closeModal(page);
  await go(page, "orders"); await check(page, "15-pending-orders", width);
  await go(page, "dealers"); await page.waitForTimeout(900); await check(page, "16-dealers-purchases", width);
  await jsClick(page, '[data-a="pay"]'); if (await page.locator(".modal").count()) { await check(page, "17-record-payment", width); await closeModal(page); }
  await go(page, "bills"); await page.waitForTimeout(1200); await check(page, "18-bills-history", width);
  await page.fill("#f-bills-q", "a"); await page.waitForTimeout(1400); await check(page, "18b-bills-history-search-results", width); // the other table of this screen
  await page.fill("#f-bills-q", ""); await page.waitForTimeout(1400);
  await page.evaluate(() => { // a bill that is Paid (the newest may have a cancel request, and some may be cancelled)
    const row = [...document.querySelectorAll("tbody tr")].find((tr) => /Paid/.test(tr.textContent) && !/Cancel/.test(tr.textContent));
    if (row) row.querySelector('[data-a="preview"]').click();
  });
  await page.waitForSelector(".paper"); await page.waitForTimeout(300);
  await check(page, "19-bill-preview-saved", width);
  await jsClick(page, '[data-a="cancel-ask"]'); if (await page.locator(".modal").count()) { await check(page, "20-cancel-bill", width); await closeModal(page); }
  if (width === 1366 || width === 390) { // the print view and the PDF
    await page.evaluate(() => { window.__printed = 0; window.print = () => { window.__printed++; }; });
    await jsClick(page, '.head [data-a="print"]'); await page.waitForTimeout(400);
    await page.emulateMedia({ media: "print" });
    if (SHOTS) {
      const dir = path.join(SHOTS, String(width)); fs.mkdirSync(dir, { recursive: true });
      await page.screenshot({ path: path.join(dir, "21-bill-print-view.png"), fullPage: true });
      fs.writeFileSync(path.join(dir, "22-bill.pdf"), await page.pdf({ preferCSSPageSize: true }));
    }
    await page.emulateMedia({ media: "screen" });
  }
  for (const tab of ["Sales", "Stock", "Expiry", "Dealer Dues"]) {
    await go(page, "reports");
    await jsClick(page, `[data-a="rtab"][data-t="${tab}"]`); await page.waitForTimeout(1000);
    await check(page, "23-reports-" + tab.toLowerCase().replace(" ", "-"), width);
  }
  await go(page, "activity"); await page.waitForTimeout(900); await check(page, "27-activity-log", width);
  await go(page, "users"); await page.waitForTimeout(900); await check(page, "28-users-and-settings", width);
  await jsClick(page, '[data-a="user-add"]'); await page.waitForSelector(".modal"); await check(page, "29-add-user", width); await closeModal(page);
  await jsClick(page, '[data-a="user-reset"]'); await page.waitForSelector(".modal"); await check(page, "30-reset-password", width); await closeModal(page);
  await jsClick(page, "#who"); await page.waitForTimeout(700); await check(page, "31-my-profile-owner", width);
}

async function staffScreens(page, width) {
  await go(page, "dashboard"); await check(page, "40-staff-dashboard", width);
  await go(page, "today"); await check(page, "41-staff-todays-bills", width);
  await go(page, "profile"); await check(page, "42-staff-my-profile", width);
  await go(page, "stock-in"); await check(page, "43-staff-stock-in", width);
}

(async () => {
  if (!PASSWORD) { console.error("Set LAYOUT_PASSWORD (the demo accounts' password)."); process.exit(2); }
  const info = await (await fetch(BASE + "/api/public/")).json();
  if (!info.demo) { console.error("REFUSED: this server is not in demo mode. The check only runs against a demo site."); process.exit(2); }
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  for (const width of WIDTHS) {
    const viewport = { width, height: HEIGHT[width] || 800 };
    // the login screens, nobody logged in
    let ctx = await browser.newContext({ viewport });
    let page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(BASE + "/"); await page.waitForSelector("#lg-user");
    await check(page, "00-login", width);
    await jsClick(page, '[data-a="forgot"]'); await page.waitForSelector("#fp-user"); await check(page, "00b-forgot-password", width);
    await ctx.close();
    ctx = await browser.newContext({ viewport });
    page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    await login(page, OWNER);
    await ownerScreens(page, width);
    await ctx.close();
    ctx = await browser.newContext({ viewport });
    page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    await login(page, STAFF);
    await staffScreens(page, width);
    await ctx.close();
    for (const e of errors) issues.push(`@${width}: JavaScript error: ${e}`);
  }
  await browser.close();
  console.log(`checked ${screens} screens at ${WIDTHS.join(", ")} px`);
  for (const i of issues) console.log("ISSUE  " + i);
  console.log(issues.length ? `RESULT: ${issues.length} problems` : "RESULT: no layout problems found");
  process.exit(issues.length ? 1 : 0);
})().catch((e) => { console.error("ERROR", e.message); process.exit(2); });
