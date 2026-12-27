from django.test import TestCase
from django.urls import reverse


class PageTests(TestCase):
    def test_public_pages_render(self):
        for name in ["home", "rules"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_there_is_no_sign_in(self):
        for path in ["/accounts/login/", "/accounts/signup/", "/accounts/logout/"]:
            self.assertEqual(self.client.get(path).status_code, 404, path)
        page = self.client.get(reverse("home"))
        self.assertNotContains(page, "Sign in")
        self.assertNotContains(page, "/accounts/")
