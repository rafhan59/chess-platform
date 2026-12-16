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

    def test_menu_lists_every_language_with_its_flag(self):
        from django.conf import settings
        r = self.client.get(reverse("home"))
        for code, name in settings.LANGUAGES:
            self.assertContains(r, f'value="{code}" lang="{code}"')
            self.assertContains(r, name)
            self.assertContains(r, f"vendor/flag-icons/{settings.LANGUAGE_FLAGS[code]}.svg")

    def test_every_language_is_translated(self):
        samples = {
            "fr": "Jouez aux échecs avec un ami", "zh-hans": "和朋友下国际象棋", "es": "Juega al ajedrez con un amigo",
            "ja": "友だちとチェスを指そう", "ko": "친구와 체스 두기", "hi": "दोस्त के साथ शतरंज खेलें",
            "ta": "நண்பருடன் சதுரங்கம் விளையாடுங்கள்", "ml": "സുഹൃത്തിനൊപ്പം ചെസ്സ് കളിക്കൂ",
            "si": "මිතුරෙකු සමඟ චෙස් ක්‍රීඩා කරන්න", "my": "သူငယ်ချင်းနှင့် စစ်တုရင်ကစားပါ",
        }
        for code, text in samples.items():
            with self.subTest(code):
                self.client.post(reverse("set_language"), {"language": code, "next": "/"})
                r = self.client.get(reverse("home"))
                self.assertContains(r, f'<html lang="{code}">')
                self.assertContains(r, text)
                self.assertContains(r, f'value="{code}" lang="{code}" aria-current="true"')
