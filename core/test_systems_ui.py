"""The screens for the four systems (Homeopathic, Ayurvedic, Allopathic, Electrohomeopathic) live in static/js/app.js, so these tests read it.

They keep the contract of each screen from being removed by accident. What the screens really DO in a browser (the filters,
the picker, the split of a mixed cart, one printed page per bill, the store details on the bill) was checked in Edge with
tools/systems_browser_check.js; see docs/HANDOVER_CHECKLIST.md.
"""
import os
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from core.models import DEFAULT_STORE_NAMES, STORE_LABEL, SYSTEM_ORDER


def source(path):
    return Path(settings.BASE_DIR, path).read_text(encoding="utf-8")


class SystemScreensTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.js = source("static/js/app.js")
        cls.css = source("static/css/app.css")

    # ---- the four systems and their store labels
    def test_the_filter_buttons_are_all_then_the_four_systems_in_the_servers_order(self):
        self.assertIn('const SYSTEMS=["Homeopathic","Ayurvedic","Allopathic","Electrohomeopathic"];', self.js)
        self.assertEqual([str(s) for s in SYSTEM_ORDER], ["Homeopathic", "Ayurvedic", "Allopathic", "Electrohomeopathic"])
        self.assertIn('${["All",...SYSTEMS].map(s=>', self.js)

    def test_the_store_labels_of_the_screens_are_the_ones_of_the_server(self):
        """"Pharmacy #1001": the Allopathic store is called Pharmacy beside its bill numbers. The same list is in both places."""
        listed = re.search(r"const STORE_LABEL=\{(.*?)\};", self.js).group(1)
        on_screen = dict(re.findall(r'(\w+):"([^"]+)"', listed))
        self.assertEqual(on_screen, {str(system): label for system, label in STORE_LABEL.items()})
        self.assertEqual(on_screen["Allopathic"], "Pharmacy")

    def test_the_fourth_system_has_a_colour_of_its_own_in_light_and_dark_themes(self):
        self.assertIn('s==="Electrohomeopathic"?"pur"', self.js)
        self.assertIn(".b-pur{background:#EDE9FE;color:#5B21B6}.t-dark .b-pur{", self.css)

    # ---- filter buttons
    def test_the_buttons_are_on_medicines_bills_history_and_above_both_medicine_pickers(self):
        self.assertIn('${sysButtons("med",f.sys)}<div class="filters">', self.js)
        self.assertIn('${sysButtons("bills",f.sys||"All")}<div class="filters">', self.js)
        combo = re.search(r"function combo\(key,label,forBill\)\{.*?\n \$\{st\.open", self.js, re.S).group(0)
        self.assertNotIn("sysButtons", combo)  # not inside the picker field: that made its label sit higher than the others
        # the buttons are their own line above the row of fields
        self.assertRegex(self.js, r'\$\{sysButtons\("nb",sysPick\("nb"\)\)\}\s*<div class="fline">\$\{combo\("nb","Select medicine",true\)\}')  # New Bill
        self.assertRegex(self.js, r'\$\{sysButtons\("si",sysPick\("si"\)\)\}\s*<div class="fline fill">\$\{combo\("si","Select medicine",false\)\}')  # Stock In

    def test_the_buttons_really_filter(self):
        self.assertIn('(sel==="All"||sysOf(m)===sel)&&medMatch(m,st.q)', self.js)                 # the pickers
        self.assertIn('(f.sys==="All"||sysOf(m)===f.sys)', self.js)                               # the Medicines list
        self.assertIn('if(f.sys&&f.sys!=="All")p.set("system",f.sys);', self.js)                  # Bills History asks the server

    # ---- the picker shows the company
    def test_a_picker_line_is_medicine_name_comma_company_with_a_small_system_tag(self):
        self.assertIn("<b>${esc(m.name)}, ${esc(m.company)} ${sysTag(sysOf(m))}</b>", self.js)
        self.assertIn("sys-tag{font-size:11px", self.css)

    def test_after_picking_the_box_shows_name_and_company_and_typing_matches_both(self):
        self.assertIn('UI.combo[k]={q:m.name+", "+m.company,id:m.id,open:false}', self.js)
        self.assertIn('split(/[\\s,]+/)', self.js)  # "arnica democo" and "arnica, democo" find the same medicine
        self.assertIn('(m.name+" "+m.company+" "+sysOf(m)).toLowerCase()', self.js)

    def test_a_typed_medicine_that_is_not_in_the_list_offers_add_new_medicine_with_that_name(self):
        self.assertIn('`+ Add new medicine &ldquo;${esc(st.q.trim())}&rdquo;`', self.js)
        add = re.search(r'case "med-add":\{.*?break\}', self.js, re.S).group(0)
        self.assertIn("UI.combo[from].q.trim()", add)           # the typed text ...
        self.assertIn("openModal({t:\"med\",from,name:typed,", add)  # ... fills the Medicine name box of the form
        self.assertIn('M.name||""', self.js)
        self.assertIn('data-a="med-add" data-from="${key}"', self.js)  # also reachable by a Receptionist (no Owner check on the button)

    # ---- the Add / Edit medicine form
    def test_the_form_has_the_asked_fields_in_the_asked_order(self):
        form = re.search(r' if\(M\.t==="med"\)\{.*?btns\(M\.id\?"Save changes":"Save medicine"\)\)\}', self.js, re.S).group(0)
        labels = re.findall(r'<label class="f"><span>([^<]*)</span>', form)
        self.assertEqual(labels, ["Medicine name", "Company name", "System", "Type", "Price per unit (₹)", "Low stock limit", "Firm / Dealer"])
        self.assertIn('<option value="">Select system</option>${SYSTEMS.map(', form)  # nothing is guessed: the user must choose
        self.assertIn('if(!system)return mErr("Choose the system: Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic.");', self.js)
        self.assertIn("const body={name,company,system,", self.js)

    # ---- the cart splits into bills
    def test_a_mixed_cart_says_how_many_bills_it_will_make_before_anything_is_saved(self):
        # "This cart will make 2 bills: Homeopathic (2 items) and Pharmacy (1 item)." (each store by its label)
        self.assertIn("`This cart will make ${gs.length} bills: ${gs.map(g=>`${storeLabel(g.system)} (${pl(g.items.length,\"item\")})`)", self.js)
        self.assertIn('<div class="note" id="nb-split" role="status">', self.js)  # shown live under the Summary
        self.assertIn("${cartNote(B)}<button class=\"btn primary lg block\" data-a=\"bill-save\"", self.js)
        # and again in a window the user must confirm, before the request is sent
        save = re.search(r'case "bill-save":\{.*?saveBills\(fromDraft,t\);break\}', self.js, re.S).group(0)
        self.assertLess(save.index("if(gs.length>1){openModal("), save.index("saveBills(fromDraft,t)"))
        self.assertIn("title:`Save ${gs.length} bills?`", save)

    def test_the_cart_is_grouped_in_the_same_fixed_order_as_the_server(self):
        self.assertIn("return SYSTEMS.filter(s=>g[s]).map(s=>({system:s,items:g[s]", self.js)
        self.assertIn("SYSTEM_ORDER = [System.HOMEOPATHIC, System.AYURVEDIC, System.ALLOPATHIC, System.ELECTROHOMEOPATHIC]", source("core/models.py"))

    def test_one_request_saves_the_whole_cart_and_a_double_click_cannot_save_it_twice(self):
        save = re.search(r"async function saveBills\(.*?\n \}finally\{UI\.saving=false\}\}", self.js, re.S).group(0)
        self.assertEqual(save.count('api("POST","/api/bills/"'), 1)  # not one request per bill
        self.assertIn("if(UI.saving)return;UI.saving=true;", save)
        self.assertIn("applyBills(r.data)", save)

    # ---- bill numbers always come with their store
    def test_a_bill_number_is_never_shown_alone(self):
        self.assertIn('const billRef=b=>storeLabel(b.system)+" #"+b.no;', self.js)
        self.assertNotRegex(self.js, r"Bill #\$\{", "a bill number was written without its store")
        self.assertNotRegex(self.js, r'"#"\+[a-z]+\.no', "a bill number was written without its store")
        self.assertNotRegex(self.js, r"[^$a-zA-Z]#\$\{[a-z]+\.no\}", "a bill number was written without its store")
        shown = re.findall(r"billRef\(", self.js)
        self.assertGreaterEqual(len(shown), 12)  # banner, paper, saved message, 3 tables, preview title and bar, cancel window, 4 messages

    def test_bills_are_searched_by_the_name_they_are_shown_with(self):
        self.assertIn("Search by bill no. (like Pharmacy #1001), patient name or phone", self.js)

    # ---- printing
    def test_one_print_click_prints_every_bill_of_the_cart_each_on_its_own_page(self):
        self.assertIn('const pv=[...document.querySelectorAll("#main .paper")];', self.js)  # all the bills on the screen, not only the first
        self.assertIn("r.innerHTML=pv.map(()=>'<table class=\"pr-frame\">", self.js)       # one frame (table) per bill
        self.assertIn(" .pr-frame + .pr-frame{break-before:page;page-break-before:always}", self.css)  # every frame after the first: new page
        self.assertEqual(self.js.count("window.print()"), 1)  # one click, one print window

    def test_the_default_paper_is_still_a5_and_the_bill_layout_is_the_same_function_for_every_bill(self):
        self.assertIn('return PAPERS[p]?p:"A5"', self.js)
        self.assertEqual(self.js.count("function paperHtml(b,draft)"), 1)
        self.assertIn("${list.map((x,i)=>(multi?bar(x,i)+cancelNote(x):\"\")+paperHtml(x,draft)).join(\"\")}", self.js)

    def test_each_bill_is_printed_with_the_details_of_its_own_store_and_only_what_is_filled_in(self):
        paper = re.search(r"function paperHtml\(b,draft\)\{.*?\n// Save the cart", self.js, re.S).group(0)
        self.assertIn('<div class="cn">${esc(b.store||storeNameFor(b.system))}</div>', paper)
        # address and phone share one line, and a missing one leaves no "Ph:" and no empty line
        self.assertIn('const contact=[b.storeAddress,b.storePhone?"Ph: "+b.storePhone:""].filter(Boolean).join(" · ")', paper)
        self.assertIn('${contact?`<div class="addr">${esc(contact)}</div>`:""}', paper)
        self.assertIn('${b.storeLicence?`<div class="addr">Licence No.: ${esc(b.storeLicence)}</div>`:""}', paper)
        self.assertIn('${b.storeGstin?`<div class="addr">GSTIN: ${esc(b.storeGstin)}</div>`:""}', paper)
        self.assertIn('${b.storeFooter?`<div class="addr" style="margin-top:6px">${esc(b.storeFooter)}</div>`:""}', paper)
        self.assertIn("<b>Bill No:</b> ${draft?\"(given on save)\":esc(billRef(b))}", paper)
        self.assertNotIn("S.clinic.address", paper)  # never today's address on an old bill
        self.assertNotIn(" · Ph: ${", paper)  # the old line that always printed "Ph:"

    def test_the_footer_comes_after_the_thank_you_line_and_the_gstin_after_the_licence(self):
        paper = re.search(r"function paperHtml\(b,draft\)\{.*?\n// Save the cart", self.js, re.S).group(0)
        self.assertLess(paper.index("Licence No.:"), paper.index("GSTIN:"))
        self.assertLess(paper.index("before leaving the counter."), paper.index("b.storeFooter"))

    def test_nothing_is_borrowed_from_another_store_on_the_screens(self):
        self.assertNotIn("printPhone", self.js)
        self.assertNotIn("printAddress", self.js)
        self.assertNotIn("Same as the Homeopathic store", self.js)
        info = re.search(r"const storeInfo=.*?\n", self.js).group(0)
        self.assertIn("phone:i.phone,address:i.address,licence:i.licence,gstin:i.gstin,footer:i.footer", info)  # a store's own values, as they are

    def test_the_draft_preview_uses_the_details_of_each_store_as_they_are_now(self):
        draft = re.search(r"UI\.draftBills=cartGroups\(items\)\.map\(.*?status:\"draft\"", self.js, re.S).group(0)
        for key in ("store:storeInfo(g.system).name", "storePhone:storeInfo(g.system).phone", "storeAddress:storeInfo(g.system).address",
                    "storeLicence:storeInfo(g.system).licence", "storeGstin:storeInfo(g.system).gstin", "storeFooter:storeInfo(g.system).footer"):
            self.assertIn(key, draft)

    def test_the_cancel_flow_is_per_bill_in_a_group(self):
        self.assertIn('${draft?"":acts(x)}</div>`', self.js)  # the bar above each saved bill has its own Cancel / Yes / No buttons
        self.assertIn('data-a="cancel-ask" data-id="${x.id}"', self.js)

    # ---- Bills History, Reports, Settings, Import
    def test_bills_history_and_todays_bills_have_a_store_column(self):
        # Bills History (the Store column leaves early on a laptop: the bill number already shows the store) and Today's Bills
        self.assertEqual(self.js.count('<th>Store</th><th class="r">Items</th>') + self.js.count('<th class="hide-md">Store</th><th class="r">Items</th>'), 2)
        self.assertEqual(self.js.count("${sysTag(b.system,b.store)}"), 2)

    def test_the_sales_report_has_sales_by_store_and_the_stock_report_a_system_column(self):
        self.assertIn("<h2>Sales by store</h2>", self.js)
        self.assertIn("(D.bySystem||[]).map(", self.js)
        self.assertIn("<th>Medicine</th><th>System</th><th class=\"r\">Stock</th>", self.js)

    def test_settings_has_a_block_for_each_store_with_every_detail_and_a_read_only_next_bill_number(self):
        cards = re.search(r"function storeCards\(\)\{.*?\.join\(\"\"\)\}\n", self.js, re.S).group(0)
        for box in ('id="c-name-${k}"', 'id="c-lic-${k}"', 'id="c-gst-${k}"', 'id="c-phone-${k}"', 'id="c-addr-${k}"', 'id="c-foot-${k}"'):
            self.assertIn(box, cards)
        for label in ("Store name", "Licence no.", "GSTIN (optional)", "Phone", "Address", "Footer line (optional)"):
            self.assertIn(f"<span>{label}</span>", cards)
        # the next number is text in the header of the block, not a box: it cannot be typed into and it is never saved with the form
        self.assertIn('<span class="next-no">Next bill number <b id="c-next-${k}" aria-readonly="true">${esc(billRef({system:st.system,no:st.nextNumber||1001}))}</b></span>', cards)
        self.assertNotRegex(cards, r'<input[^>]*id="c-next')
        self.assertIn("Only what is filled in is printed. Nothing is taken from another store.", cards)
        self.assertIn("${storeCards()}", self.js)
        self.assertIn(".store-box{", self.css)
        self.assertIn(".next-no{", self.css)

    def test_the_next_number_shown_stays_right(self):
        self.assertIn("if(st&&b.no+1>(st.nextNumber||0))st.nextNumber=b.no+1", self.js)  # after a bill is saved
        self.assertIn('if(v==="users")loadStore().then(', self.js)                        # fresh every time Settings is opened

    def test_saving_settings_sends_the_main_store_with_the_owner_and_the_other_three_stores_apart(self):
        submit = re.search(r'if\(f==="clinic"\)\{.*?return\}', self.js, re.S).group(0)
        self.assertIn('SYSTEMS.map(s=>{const k=s.toLowerCase();return{system:s,name:val("c-name-"+k),phone:val("c-phone-"+k),address:val("c-addr-"+k),licence:val("c-lic-"+k),gstin:val("c-gst-"+k),footer:val("c-foot-"+k)}})', submit)
        self.assertIn('clinic:{name:m.name,doctor:val("c-doctor"),phone:m.phone,address:m.address,licence:m.licence,gstin:m.gstin,footer:m.footer},stores:stores.slice(1)', submit)
        self.assertNotIn("nextNumber", submit)  # the next bill number is never sent back

    # ---- the store filter of the dashboard and the reports
    def test_the_filter_buttons_are_all_stores_then_each_store_by_its_label(self):
        buttons = re.search(r"const storeButtons=.*?\n", self.js).group(0)
        self.assertIn('[["All","All stores"],...SYSTEMS.map(s=>[s,storeLabel(s)])]', buttons)  # "Pharmacy" for the Allopathic store
        self.assertIn('data-a="store" data-k="${key}" data-s="${s}"', buttons)

    def test_the_dashboard_and_the_reports_have_the_filter_and_ask_the_server_for_one_store(self):
        self.assertIn('${storeButtons("dash",sel)}<div class="cards">', self.js)
        self.assertIn('storeButtons("reports",rsel)', self.js)
        self.assertIn('"/api/reports/overview/?system="+encodeURIComponent(f)', self.js)
        self.assertIn('${st==="All"?"":"&system="+encodeURIComponent(st)}', self.js)  # the sales report
        action = re.search(r'case "store":\{.*?break\}', self.js, re.S).group(0)
        self.assertIn("UI.storeFilter[k]=s", action)
        self.assertIn("RP.sales=null;RP.staleSales=true", action)  # the report is asked again, and the old store's numbers are not left on screen

    def test_sales_by_store_stays_on_both_screens(self):
        self.assertEqual(self.js.count("<h2>Sales by store</h2>"), 2)  # the dashboard and the sales report
        self.assertIn("(D.bySystem||[]).map(", self.js)
        self.assertIn("(ov.byStore||[]).map(", self.js)

    def test_the_menu_badge_of_cancel_requests_still_counts_all_stores(self):
        """The dashboard keeps the numbers of one store in S.ovF, apart from S.ov, which has all stores and feeds the badge."""
        self.assertIn("const reqCount=isDoc()&&S.ov?S.ov.cancelRequests:0;", self.js)
        self.assertIn("S.ovF=r2.data", self.js)
        self.assertIn('const ov=(sel==="All"?S.ov:ready?S.ovF:null)', self.js)

    def test_the_alerts_and_the_stock_and_expiry_reports_follow_the_chosen_store(self):
        self.assertIn('function alerts(sel){const out=[];const keep=m=>!sel||sel==="All"||sysOf(m)===sel;', self.js)
        self.assertIn("function alertsTable(limit,sel){const al=alerts(sel);", self.js)
        self.assertIn('S.medicines.filter(m=>m.active&&(storeSel("reports")==="All"||sysOf(m)===storeSel("reports")))', self.js)
        self.assertIn('(storeSel("reports")==="All"||sysOf(med(b.medId))===storeSel("reports"))', self.js)

    def test_dealer_dues_has_no_store_filter_because_dealers_belong_to_no_store(self):
        self.assertIn('(tab==="Dealer Dues"?`<div class="note">Dealer dues are for all stores together.</div>`:storeButtons("reports",rsel))', self.js)

    def test_a_receptionist_never_gets_the_filter_or_the_totals(self):
        self.assertIn('const sel=isDoc()?storeSel("dash"):"All";', self.js)

    def test_the_import_window_lists_the_staff_columns_and_the_system_rule(self):
        self.assertIn("Medicine name, Company, System, Type, Price, Low stock limit, Dealer, Batch no, Expiry, Qty, Buy price.", self.js)
        self.assertIn("<b>System</b> is Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic (empty means Homeopathic)", self.js)

    def test_no_store_name_is_written_in_the_code(self):
        """The names are typed by the Owner in Settings. The only names in the code are the neutral placeholders and the demo's."""
        models = source("core/models.py")
        self.assertIn('store_name = models.CharField(max_length=100, default="My Homeopathic Store")', models)
        self.assertEqual({str(s): n for s, n in DEFAULT_STORE_NAMES.items()},
                         {"Ayurvedic": "My Ayurvedic Store", "Allopathic": "My Pharmacy", "Electrohomeopathic": "My Electrohomeopathic Store"})
        # The real names are never written in this public file. Set them on your own computer before a release, e.g.
        # REAL_NAMES_TO_BLOCK="Name One,Name Two" (comma separated), like the demo test does. With nothing set, this checks nothing.
        for real in filter(None, os.environ.get("REAL_NAMES_TO_BLOCK", "").split(",")):
            for path in ("static/js/app.js", "core/models.py", "billing/services.py", "billing/models.py", "core/management/commands/seed_demo.py"):
                self.assertNotIn(real.lower(), source(path).lower(), f"{real} is in {path}")
