/*
 * DEV-ONLY check, run by hand (it is not part of `manage.py test`). See docs/SECURITY.md, "Browser check for XSS".
 *
 * It saves script tags and HTML in every free-text field of a DEMO copy of the app (owner and receptionist screens),
 * then opens every screen and window in a real Edge browser and looks for anything that turned into HTML: an <img> with
 * onerror, an <svg> with onload, an inline <script>, any element with an on...= attribute. It also counts alert() calls
 * and Content-Security-Policy violations, and checks that the typed text is visible on the screens as plain text.
 *
 * It WRITES TEST DATA, so it refuses to run unless the server is the public-demo kind (DEMO_MODE on, fake data).
 * For the strongest check start that demo server with CSP_ENABLED=False: then only the app's own escaping protects it.
 *
 *   cd tools && npm install            (installs playwright-core, uses the Edge that is already on Windows)
 *   XSS_USERNAME=demo.owner XSS_PASSWORD=<demo password> node xss_browser_check.js http://127.0.0.1:8000
 */
const { chromium } = require("playwright-core");

const BASE = (process.argv[2] || "http://127.0.0.1:8000").replace(/\/$/, "");
const OWNER = { user: process.env.XSS_USERNAME || "demo.owner", password: process.env.XSS_PASSWORD || "" };
const STAFF = { user: process.env.XSS_STAFF_USERNAME || "demo.staff", password: process.env.XSS_STAFF_PASSWORD || process.env.XSS_PASSWORD || "" };

const PAYLOADS = [
  "<script>alert(1)</script>",
  '"><img src=x onerror=alert(1)>',
  "'><svg/onload=alert(1)>",
  "<b onmouseover=alert(1)>x</b>",
  "</td></tr><script>alert(1)</script>",
  "javascript:alert(1)",
  "{{7*7}} ${7*7} {% load x %}",
  "&lt;script&gt;alert(1)&lt;/script&gt;",
];
const NAV = ["dashboard", "new-bill", "stock-in", "medicines", "orders", "dealers", "bills", "reports", "activity", "users", "profile", "today"];

const report = { screens: 0, injected: [], alerts: 0, csp: 0, pageErrors: [], textSeen: 0, skipped: [] };

async function api(page, method, path, body) {
  return page.evaluate(async ([method, path, body]) => {
    const m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    const r = await fetch(path, {
      method, credentials: "same-origin", body: body === undefined ? undefined : JSON.stringify(body),
      headers: { "Content-Type": "application/json", "X-CSRFToken": m ? decodeURIComponent(m[1]) : "" },
    });
    let data = null;
    try { data = await r.json(); } catch (e) { /* not JSON */ }
    return { status: r.status, data };
  }, [method, path, body]);
}

async function login(page, who) {
  await page.goto(BASE + "/");
  await page.waitForSelector("#lg-user");
  await page.fill("#lg-user", who.user);
  await page.fill("#lg-pass", who.password);
  await page.click("[type=submit], button.primary");
  await page.waitForSelector("#main", { timeout: 15000 });
}

async function audit(page, label) {
  report.screens++;
  const found = await page.evaluate((payloads) => {
    const bad = [];
    document.querySelectorAll("img[src='x'], svg[onload], script:not([src])").forEach((el) => bad.push(el.outerHTML.slice(0, 80)));
    document.querySelectorAll("*").forEach((el) => {
      for (const a of el.getAttributeNames()) if (a.startsWith("on")) bad.push(`<${el.tagName.toLowerCase()} ${a}>`);
    });
    const text = document.body.innerText;
    return { bad, visible: payloads.filter((p) => text.includes(p)).length, alerts: window.__alerts || 0, csp: (window.__csp || []).length };
  }, PAYLOADS);
  if (found.bad.length) report.injected.push({ screen: label, elements: found.bad });
  report.textSeen += found.visible;
  report.alerts = Math.max(report.alerts, found.alerts);
  report.csp = Math.max(report.csp, found.csp);
}

async function clickIf(page, selector, label, nth = 0) {
  const el = page.locator(selector).nth(nth);
  if (await el.count()) {
    await el.click({ timeout: 4000 }).catch(() => report.skipped.push(label + " (click failed)"));
    await page.waitForTimeout(250);
    return true;
  }
  report.skipped.push(label + " (nothing to click)");
  return false;
}

async function visitScreens(page, role) {
  for (const key of NAV) {
    if (!(await page.locator(`[data-go="${key}"]`).count())) continue;
    await page.click(`[data-go="${key}"]`);
    await page.waitForTimeout(500);
    await audit(page, `${role}: ${key}`);
    if (key === "reports") {
      for (const tab of ["Sales", "Stock", "Expiry", "Dealer Dues"]) {
        await clickIf(page, `[data-a="rtab"][data-t="${tab}"]`, "report tab " + tab);
        await page.waitForTimeout(400);
        await audit(page, `${role}: reports/${tab}`);
      }
    }
    if (key === "bills" || key === "activity") {
      await page.locator("details.grp").evaluateAll((els) => els.forEach((d) => (d.open = true)));
      await page.waitForTimeout(500);
      await audit(page, `${role}: ${key} (all groups open)`);
    }
    for (const [action, name] of [["batches", "batches window"], ["med-edit", "edit medicine window"], ["order-view", "order window"],
                                  ["order-recv", "mark received window"], ["pay", "payment window"], ["user-edit", "edit user window"],
                                  ["user-add", "add user window"], ["dealer-add", "add dealer window"], ["import-open", "import window"],
                                  ["cancel-ask", "cancel window"], ["preview", "bill preview"]]) {
      if (await page.locator(`[data-a="${action}"]`).count()) {
        await clickIf(page, `[data-a="${action}"]`, name);
        await audit(page, `${role}: ${key} > ${name}`);
        if (action === "preview") await clickIf(page, '[data-a="back"]', "back from preview");
        else await clickIf(page, '[data-a="close"]', "close " + name);
      }
    }
  }
}

(async () => {
  if (!OWNER.password) { console.error("Set XSS_USERNAME and XSS_PASSWORD (the demo owner's)."); process.exit(2); }
  const info = await (await fetch(BASE + "/api/public/")).json();
  if (!info.demo) {
    console.error("REFUSED: this server is not in demo mode. The check writes test data, so it only runs against a demo site.");
    process.exit(2);
  }
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await context.addInitScript(() => {
    window.__alerts = 0; window.__csp = [];
    window.alert = () => { window.__alerts++; };
    document.addEventListener("securitypolicyviolation", (e) => window.__csp.push(e.violatedDirective));
  });
  const page = await context.newPage();
  page.on("dialog", (d) => d.dismiss());
  page.on("pageerror", (e) => report.pageErrors.push(String(e).slice(0, 120)));

  // ---- login page itself: typed text in the boxes
  await page.goto(BASE + "/");
  await page.fill("#lg-user", PAYLOADS[1]);
  await audit(page, "login page with a payload typed in");

  // ---- owner: save the payloads everywhere
  await login(page, OWNER);
  const today = new Date().toISOString().slice(0, 10);
  const expiry = new Date(Date.now() + 800 * 86400000).toISOString().slice(0, 7);
  const failed = [];
  const must = (r, what) => { if (r.status >= 300) failed.push(`${what}: ${r.status} ${JSON.stringify(r.data).slice(0, 100)}`); return r; };
  for (const [n, p] of PAYLOADS.entries()) {
    const tag = `${p} #${n}`;
    const dealer = must(await api(page, "POST", "/api/dealers/", { name: tag, contact: p, phone: "" }), "dealer").data?.dealer;
    const med = must(await api(page, "POST", "/api/medicines/", { name: tag, company: p, system: "Homeopathic", dealerId: dealer ? dealer.id : "", type: "Tablet", price: "10.00", low: 5 }), "medicine").data?.medicine;
    if (!dealer || !med) continue;
    const stock = must(await api(page, "POST", "/api/purchases/", { dealerId: dealer.id, billNo: `${p} ${n}`.slice(0, 50), date: today, status: "received", expected: null,
      items: [{ medId: med.id, qty: 50, buy: "5.00", batch: `${p}${n}`.slice(0, 50), mfg: "", exp: expiry }] }), "stock in").data;
    if (stock) must(await api(page, "POST", `/api/purchases/${stock.purchase.id}/payments/`, { amount: "1.00", date: today, mode: "Cash", reference: p }), "payment");
    must(await api(page, "POST", "/api/purchases/", { dealerId: dealer.id, billNo: `order ${p} ${n}`.slice(0, 50), date: today, status: "pending",
      expected: today, items: [{ medId: med.id, qty: 3, buy: "5.00" }] }), "pending order");
    const bill = must(await api(page, "POST", "/api/bills/", { patient: tag, age: 30, address: p, phone: "", items: [{ medId: med.id, qty: 1 }] }), "bill").data?.bill;
    if (bill && n % 2 === 0) must(await api(page, "POST", `/api/bills/${bill.id}/cancel-request/`, { reason: p }), "cancel request");
    if (bill && n % 2 === 1) must(await api(page, "POST", `/api/bills/${bill.id}/cancel/`, { reason: p }), "cancel");
    must(await api(page, "POST", "/api/users/", { name: tag, username: `xss${n}`, email: `xss${n}@example.com`, phone: "0000000002", role: "Receptionist", temp_password: "Str0ng!Pass#1" }), "user");
  }
  must(await api(page, "PATCH", "/api/store/", {
    clinic: { name: PAYLOADS[3], doctor: PAYLOADS[1], phone: "90000 00001", address: PAYLOADS[2], licence: PAYLOADS[0], footer: PAYLOADS[5] },
    stores: ["Ayurvedic", "Allopathic", "Electrohomeopathic"].map((system, i) => ({ system, name: PAYLOADS[4 + i], phone: "90000 00002", address: PAYLOADS[2], licence: PAYLOADS[1 + i], footer: PAYLOADS[i] })),
  }), "store");
  must(await api(page, "PATCH", "/api/auth/me/", { name: PAYLOADS[0], phone: "0000000001", email: "demo.owner@example.com" }), "profile");
  if (failed.length) { console.error("Could not save some test data:\n  " + failed.join("\n  ")); }

  // ---- owner: every screen and window
  await page.goto(BASE + "/");
  await page.waitForSelector("#main", { timeout: 15000 });
  await visitScreens(page, "owner");

  // ---- the typed draft screens: New Bill and Stock In with payloads typed in
  await clickIf(page, '[data-go="new-bill"]', "new bill");
  await page.fill("#nb-patient", PAYLOADS[1]).catch(() => report.skipped.push("patient box"));
  await page.fill("#nb-addr", PAYLOADS[2]).catch(() => report.skipped.push("address box"));
  await page.fill("#nb-med", PAYLOADS[0]).catch(() => report.skipped.push("medicine search box"));
  await page.waitForTimeout(400);
  await audit(page, "owner: new bill with payloads typed in");
  await clickIf(page, '[data-go="stock-in"]', "stock in");
  await page.fill("#si-bill", PAYLOADS[3]).catch(() => report.skipped.push("dealer bill box"));
  await page.fill("#si-batch", PAYLOADS[4]).catch(() => report.skipped.push("batch box"));
  await audit(page, "owner: stock in with payloads typed in");

  // ---- receptionist: her screens
  await context.clearCookies();
  await login(page, STAFF);
  await visitScreens(page, "receptionist");

  await browser.close();
  console.log(JSON.stringify({ ...report, injected: report.injected.length ? report.injected : "none" }, null, 2));
  const ok = !report.injected.length && report.alerts === 0 && report.textSeen > 0 && !failed.length;
  console.log(ok ? "RESULT: nothing turned into HTML; typed text was shown as plain text." : "RESULT: PROBLEM (see above)");
  process.exit(ok ? 0 : 1);
})();
