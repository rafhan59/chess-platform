from django.test import TestCase
from django.urls import reverse


class LanguageTests(TestCase):
    def test_english_by_default(self):
        r = self.client.get(reverse("home"))
        self.assertContains(r, '<html lang="en">')
        self.assertContains(r, "Play chess with a friend")

    def test_switch_to_bangla_and_back(self):
        r = self.client.post(reverse("set_language"), {"language": "bn", "next": "/rules/"})
        self.assertRedirects(r, "/rules/", fetch_redirect_response=False)
        r = self.client.get(reverse("home"))
        self.assertContains(r, '<html lang="bn">')
        self.assertContains(r, "বন্ধুর সঙ্গে দাবা খেলুন")
        self.assertContains(r, "বুলেট")
        self.client.post(reverse("set_language"), {"language": "en", "next": "/"})
        self.assertContains(self.client.get(reverse("home")), "Play chess with a friend")

    def test_unknown_next_url_is_not_followed(self):
        r = self.client.post(reverse("set_language"), {"language": "bn", "next": "https://evil.example/"})
        self.assertEqual(r["Location"], "/")
