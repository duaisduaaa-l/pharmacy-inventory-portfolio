"""The layout rules of the whole app. They live in ONE shared system (static/css/app.css), not in fixes for single pages.

What a screen really looks like at 1920, 1366, 1024 and phone width (boxes level in every row, labels on one line, no sideways
scrolling) is measured in a real Edge browser by tools/layout_check.js; see docs/HANDOVER_CHECKLIST.md. These tests keep the rules
themselves, so a later change cannot quietly bring the old problems back.
"""
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


def source(path):
    return Path(settings.BASE_DIR, path).read_text(encoding="utf-8")


class SharedControlSizeTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.css = source("static/css/app.css")
        cls.js = source("static/js/app.js")

    def rule(self, selector):
        found = re.search(r"(?:^|\n|\})" + re.escape(selector) + r"\{([^}]*)\}", self.css)
        self.assertIsNotNone(found, selector)
        return found.group(1)

    def test_two_heights_are_defined_once_and_every_control_uses_them(self):
        self.assertIn(":root{--h:44px;--h-sm:32px}", self.css)
        self.assertIn("height:var(--h);min-height:var(--h)", self.rule(".in"))          # inputs and dropdowns
        self.assertIn("min-height:var(--h)", self.rule(".btn"))                          # buttons
        self.assertIn("min-height:var(--h-sm)", self.rule(".btn.sm"))                    # the small buttons inside table rows
        self.assertIn("min-height:var(--h)", self.rule(".tabs"))                         # filter chips
        self.assertIn("height:calc(var(--h) - 10px)", self.rule(".tabs button"))         # ... and the chips inside (4px padding and 1px border each side)
        self.assertNotRegex(self.rule(".btn.lg"), r"padding:\d+px")                      # the large button is no taller than the others
        self.assertNotIn("min-height:40px", self.css)                                    # the old odd height of the paper dropdown

    def test_a_field_is_a_label_line_of_one_fixed_height_then_the_box(self):
        self.assertIn("display:flex;flex-direction:column", self.rule(".f"))
        label = self.rule(".f>span:not(.pw)")
        for part in ("line-height:20px", "height:20px", "white-space:nowrap", "text-overflow:ellipsis"):  # a label never wraps and never pushes its box down
            self.assertIn(part, label)

    def test_a_row_of_fields_starts_every_field_at_the_same_top_with_equal_columns(self):
        grid = self.rule(".fgrid")
        self.assertIn("align-items:start", grid)
        self.assertIn("repeat(auto-fit,minmax(190px,1fr))", grid)
        self.assertIn("repeat(2,minmax(0,1fr))", self.rule(".fgrid.c2"))
        self.assertIn("@container (max-width:460px){.fgrid.c2{grid-template-columns:minmax(0,1fr)}}", self.css)  # one column in a narrow window
        self.assertIn("align-items:flex-end", self.rule(".fline"))  # a row with a button at the end: bottoms on one line

    def test_a_hidden_field_really_disappears(self):
        self.assertIn("[hidden]{display:none!important}", self.css)


class NoOddOneOutTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.css = source("static/css/app.css")
        cls.js = source("static/js/app.js")

    def test_no_row_is_fixed_by_hand_on_its_own_page(self):
        self.assertNotIn('class="row" style="align-items:flex-end"', self.js)
        self.assertNotIn('style="align-items:end', self.js)
        self.assertEqual(len(re.findall(r'<div class="fline[ "]', self.js)), 2)  # the medicine rows of New Bill and Stock In use the shared row

    def test_help_text_and_links_are_below_the_row_not_inside_it(self):
        self.assertNotIn("<small><button", self.js)  # the old "+ Add new dealer" inside the dealer field
        self.assertIn('<p class="hint"><button class="link" data-a="dealer-add" type="button">+ Add new dealer</button></p>', self.js)
        self.assertIn('<p class="hint">You get a "Low stock" alert when stock goes below the low stock limit.</p>', self.js)
        self.assertIn('<p class="hint">The bill fits the paper size when printed.', self.js)
        self.assertIn('<p class="hint">From date and To date are used only for "Between two dates".</p>', self.js)
        self.assertIn("<small>Only needed when you change your email.</small>", self.js)  # not inside the label of the field any more

    def test_labels_are_short_enough_to_stay_on_one_line(self):
        for label in re.findall(r"<label class=\"f[^\"]*\"[^>]*><span>([^<]*)</span>", self.js):
            self.assertLessEqual(len(label), 26, label)

    def test_the_system_chips_are_their_own_line_above_the_picker_row(self):
        combo = re.search(r"function combo\(key,label,forBill\)\{.*?\n \$\{st\.open", self.js, re.S).group(0)
        self.assertNotIn("sys-filter", combo)

    def test_the_store_details_form_has_owner_and_paper_size_on_one_line_and_save_at_the_bottom(self):
        form = re.search(r'<form class="box pad" data-form="clinic">.*?</form>', self.js, re.S).group(0)
        self.assertIn('<div class="fgrid c2"><label class="f"><span>Owner name</span>', form)
        self.assertLess(form.index("Owner name"), form.index("${storeCards()}"))
        self.assertLess(form.index("${storeCards()}"), form.index('<div class="form-foot"><button class="btn primary" type="submit">Save store details</button></div>'))
        self.assertEqual(form.count('type="submit"'), 1)  # one Save, at the end
        self.assertIn(".form-foot{display:flex;justify-content:flex-end", self.css)

    def test_each_store_block_is_a_fixed_grid_with_the_next_bill_number_in_its_header(self):
        self.assertIn("repeat(3,minmax(0,1fr))", re.search(r"\.store-grid\{([^}]*)\}", self.css).group(1))
        self.assertIn("@container (max-width:640px){.store-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}", self.css)
        cards = re.search(r"function storeCards\(\)\{.*?\.join\(\"\"\)\}\n", self.js, re.S).group(0)
        self.assertLess(cards.index('class="store-head"'), cards.index("Next bill number"))
        self.assertLess(cards.index("Next bill number"), cards.index('class="fgrid store-grid"'))  # in the header, not as a seventh box in the grid

    def test_the_big_tables_become_lists_of_cards_before_they_would_scroll_sideways(self):
        self.assertIn("@media (max-width:1100px){\n .tbl-auto thead", self.css.replace("\r\n", "\n"))
        self.assertIn("@media (max-width:1600px){.hide-md{display:none}}", self.css)

    def test_a_column_of_actions_or_numbers_has_its_heading_on_the_same_side_as_its_cells(self):
        self.assertRegex(self.css, r"\.td-acts\{[^}]*text-align:right")
        self.assertEqual(len(re.findall(r"<th></th>", self.js)), 0)  # an empty heading above right-aligned cells was on the left
        self.assertIn('<th class="r">Amount</th>`:""}<th class="r"></th></tr></thead>', self.js)

    def test_the_bill_on_paper_is_not_touched_by_the_control_sizes(self):
        paper = "\n".join(line for line in self.css.splitlines() if line.startswith(".paper") or "#print-root" in line or ".pr-" in line)
        self.assertNotIn("var(--h)", paper)


class LongTextCannotBreakTheLayoutTests(SimpleTestCase):
    """A very long name, company or bill number wraps inside its own cell, card or window title. It never makes a table, a card or
    the whole page wider than the space it has (this is what made a page scroll sideways with long names)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.css = source("static/css/app.css")

    def test_cells_cards_and_window_titles_wrap_long_words(self):
        self.assertRegex(self.css, r"\ntd\{[^}]*overflow-wrap:break-word")  # in a table a long name wraps between words (see NoBrokenWordsInTablesTests)
        self.assertIn(".tbl-cards td{overflow-wrap:anywhere}", self.css)   # in a card a single over-long word may be cut as a last resort
        self.assertIn(".tbl-auto td{overflow-wrap:anywhere}", self.css)
        self.assertRegex(self.css, r"\.card\{min-width:0;overflow-wrap:anywhere")
        self.assertIn(".modal-h>div:first-child{min-width:0;overflow-wrap:anywhere}", self.css)

    def test_the_summary_cards_may_shrink_below_the_old_160px_minimum_in_a_narrow_window(self):
        self.assertIn("repeat(auto-fit,minmax(min(160px,100%),1fr))", self.css)

    def test_action_buttons_of_a_row_always_stay_on_one_line(self):
        self.assertRegex(self.css, r"\.acts\{[^}]*flex-wrap:nowrap")
        self.assertRegex(self.css, r"\.acts\{[^}]*white-space:nowrap")
        self.assertNotRegex(self.css, r"\.acts\{[^}]*flex-wrap:wrap")
        self.assertRegex(self.css, r"\.td-acts\{[^}]*white-space:nowrap")
        self.assertRegex(self.css, r"\.acts\{[^}]*gap:6px")

    def test_on_a_phone_the_buttons_get_smaller_but_stay_in_one_row(self):
        self.assertIn("@media (max-width:480px){.acts .btn.sm{padding:0 8px;font-size:12.5px}.acts{gap:5px}}", self.css)

    def test_other_columns_make_room_for_the_buttons(self):
        css = self.css.replace("\r\n", "\n")
        self.assertIn("@media (max-width:1600px){.hide-md{display:none}}", css)
        self.assertIn(".tbl-auto .hide-md{display:block}", css)        # in the card layout the hidden column comes back
        self.assertIn("@media (max-width:1600px){.tree-tbl{padding:2px 12px 14px 28px}}", css)
        js = source("static/js/app.js")
        self.assertIn('<th class="hide-md">Billed by</th>', js)
        self.assertIn('<th class="hide-md">Store</th>', js)             # the bill number already shows the store


class NoBrokenWordsInTablesTests(SimpleTestCase):
    """A price, a quantity, a status, a date, a bill number or a short word is never broken in the middle ("210.0" then "0",
    "Capsul" then "e"). Only the long text columns wrap, and only between words. tools/layout_check.js measures it in a real browser."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.css = source("static/css/app.css").replace("\r\n", "\n")
        cls.js = source("static/js/app.js")

    def test_a_cell_is_never_cut_anywhere_in_a_table(self):
        self.assertRegex(self.css, r"\ntd\{[^}]*overflow-wrap:break-word")  # not "anywhere": that lets a word break in the middle
        self.assertNotRegex(self.css, r"\ntd\{[^}]*overflow-wrap:anywhere")

    def test_every_column_except_the_long_text_ones_is_nowrap(self):
        self.assertIn("td.nw{white-space:nowrap}", self.css)
        self.assertIn('td.classList.add(TEXT_COLS.has(hs[i]||"")?"tx":"nw")', self.js)  # one shared place, no per-table fixes
        columns = re.search(r"const TEXT_COLS=new Set\(\[([^\]]*)\]\)", self.js).group(1)
        for text_column in ("Medicine", "Company", "Firm / Dealer", "Patient", "Dealer", "Name"):
            self.assertIn('"%s"' % text_column, columns)
        for short_column in ("Price", "Stock", "Low limit", "Qty", "Amount", "Status", "Date", "Bill No.", "Type", "Time", "Batch", "Expiry"):
            self.assertNotIn('"%s"' % short_column, columns)

    def test_the_type_column_is_cut_with_dots_and_has_the_full_text_in_a_tooltip(self):
        self.assertIn("td.nw.ell{max-width:24ch;overflow:hidden;text-overflow:ellipsis}", self.css)
        self.assertIn('<td class="ell" data-l="Type" title="${esc(typeLabel(m))}">${esc(typeLabel(m))}</td>', self.js)

    def test_a_long_text_column_has_a_limit_and_the_least_important_columns_leave_first(self):
        self.assertIn("td.tx{max-width:32ch}", self.css)
        self.assertIn("@media (max-width:1600px){.hide-md{display:none}}", self.css)
        self.assertIn('<th class="hide-md">Firm / Dealer</th>', self.js)
        self.assertIn('<th class="r hide-md">Low limit</th>', self.js)

    def test_in_the_card_layout_the_cells_may_wrap_again(self):
        for table in ("tbl-cards", "tbl-auto"):
            self.assertIn(".%s td.nw{white-space:normal}" % table, self.css)
            self.assertIn(".%s td.tx{max-width:none}" % table, self.css)

    def test_the_main_column_and_the_filters_cannot_be_widened_by_a_long_dropdown_entry(self):
        self.assertIn("grid-template-columns:minmax(0,1fr);align-content:start", self.css)
        self.assertIn(".filters .in{width:auto;min-width:150px;max-width:100%}", self.css)
