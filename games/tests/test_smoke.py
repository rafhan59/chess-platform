from django.test import TestCase
from django.urls import reverse


class PageTests(TestCase):
    def test_public_pages_render(self):
        for name in ["home", "rules", "accounts:login", "accounts:signup"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_signup_keeps_guest_games(self):
        r = self.client.post(reverse("games:create"), {"time_control": "5+0", "color": "white"})
        room = r["Location"]
        self.client.post(reverse("accounts:signup"),
                         {"username": "rafa", "password1": "a-strong-pass-123", "password2": "a-strong-pass-123"})
        page = self.client.get(room)
        self.assertContains(page, 'id="board"')  # still seated after creating an account
