from django.test import TestCase


class HomeTimeCardTests(TestCase):
    def test_cards_say_what_the_numbers_mean(self):
        page = self.client.get("/")
        for text in ("1 min each<br>No extra time", "2 min each<br>+1 sec per move",
                     "15 min each<br>+10 sec per move", ">No time limit</span>"):
            self.assertContains(page, text)

    def test_cards_and_name_placeholder_are_translated(self):
        self.client.cookies["django_language"] = "bn"
        page = self.client.get("/")
        self.assertContains(page, "প্রত্যেকে ১৫ মিনিট<br>প্রতি চালে +১০ সেকেন্ড")
        self.assertContains(page, 'placeholder="আপনার নাম"')

    def test_missing_name_message_is_translated(self):
        self.client.cookies["django_language"] = "bn"
        page = self.client.post("/game/new/", {"quick": "3+2"})
        self.assertContains(page, "আপনার নাম লিখুন।</li>", status_code=400)

    def test_stylesheet_address_changes_with_its_content(self):
        self.assertRegex(self.client.get("/").content.decode(), r'href="/static/css/site\.css\?v=[0-9a-f]{8}"')
