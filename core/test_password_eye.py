"""The show/hide eye on password boxes lives only in the front end, so these tests read static/js/app.js.

What the buttons really do in a browser (toggle, keyboard, hidden again after submit) was checked by hand in Edge; these tests
keep the parts that matter for safety from being removed by accident.
"""
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class PasswordEyeTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.js = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")

    def test_the_button_never_submits_a_form_and_is_labelled_for_screen_readers(self):
        box = re.search(r"const pwBox=.*", self.js).group(0)
        self.assertIn('class="pw-eye" type="button"', box)
        self.assertIn('aria-label="Show password"', box)
        self.assertIn('aria-pressed="false"', box)
        self.assertIn('"Hide password"', self.js)  # the label after it was clicked

    def test_every_password_box_goes_through_the_helper_so_each_one_has_an_eye(self):
        self.assertEqual(len(re.findall(r'<input[^>]*type="password"', self.js)), 1)  # only inside pwBox itself
        self.assertEqual(len(re.findall(r"pwBox\(", self.js)), 9)  # the 9 boxes: login, 2 forgot, 2 first login, 1 profile, 3 change

    def test_the_boxes_start_hidden_and_go_back_to_hidden_on_submit_and_when_the_page_is_left(self):
        self.assertIn('document.addEventListener("submit",e=>hidePasswords(e.target),true)', self.js)
        self.assertIn('addEventListener("pagehide",()=>hidePasswords())', self.js)

    def test_a_shown_password_is_never_saved_in_a_draft(self):
        """While shown, the box is type=text, so the draft saver must skip it by its wrapper, not only by its type."""
        self.assertIn('el.type!=="password"&&!el.closest(".pw")', self.js)

    def test_the_attributes_of_the_boxes_are_unchanged(self):
        for attrs in ('id="lg-pass" name="pass" autocomplete="current-password" placeholder="Enter password"',
                      'id="p-curpw" autocomplete="current-password"', 'id="pw-cur" autocomplete="current-password"',
                      'id="pw-new" autocomplete="new-password"', 'id="pw-new2" autocomplete="new-password"'):
            self.assertIn(attrs, self.js)
