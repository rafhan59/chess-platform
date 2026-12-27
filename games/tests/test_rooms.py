import threading
from datetime import timedelta
from unittest import skipUnless

from django.contrib.auth.models import User
from django.db import connection, connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Player
from games import services, tokens
from games.models import Game, GameStatus

from .helpers import active_game, make_players


class RoomServiceTests(TestCase):
    def test_token_is_hashed_and_unpredictable(self):
        p, = make_players(1)
        game, token = services.create_game(p, "5+0", "white")
        self.assertGreaterEqual(len(token), 32)
        self.assertNotIn(token, game.invite_token_hash)
        self.assertEqual(game.invite_token_hash, tokens.hash_token(token))
        self.assertNotEqual(str(game.id), token)
        self.assertEqual(services.find_game_by_token(token), game)
        self.assertIsNone(services.find_game_by_token("x" * 32))

    def test_creator_takes_chosen_seat_and_friend_gets_other(self):
        a, b = make_players()
        game, _ = services.create_game(a, "unlimited", "black")
        self.assertEqual(game.black, a)
        game, seat, started = services.join_game(game.id, b)
        self.assertEqual(seat, "white")
        self.assertTrue(started)
        self.assertEqual(game.status, GameStatus.ACTIVE)

    def test_join_is_idempotent(self):
        game, _, w, b = active_game()
        _, seat, started = services.join_game(game.id, b)
        self.assertEqual((seat, started), ("black", False))

    def test_third_player_cannot_take_a_seat(self):
        game, _, w, b = active_game()
        c = Player.objects.create(display_name="C")
        with self.assertRaises(services.GameError):
            services.join_game(game.id, c)
        game.refresh_from_db()
        self.assertEqual((game.white, game.black), (w, b))

    def test_expired_invitation(self):
        a, b = make_players()
        game, token = services.create_game(a)
        Game.objects.filter(pk=game.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        with self.assertRaises(services.GameError) as ctx:
            services.join_game(game.id, b)
        self.assertEqual(ctx.exception.code, "expired")
        self.assertEqual(services.find_game_by_token(token).status, GameStatus.EXPIRED)

    def test_cancel_only_by_creator_and_only_while_waiting(self):
        a, b = make_players()
        game, _ = services.create_game(a)
        with self.assertRaises(services.GameError):
            services.cancel_game(game.id, b)
        services.cancel_game(game.id, a)
        with self.assertRaises(services.GameError):
            services.join_game(game.id, b)

    def test_wrong_turn_and_stale_and_duplicate_moves(self):
        game, _, w, b = active_game()
        with self.assertRaises(services.GameError) as ctx:
            services.make_move(game.id, b, "e7e5", 0)
        self.assertEqual(ctx.exception.code, "not_your_turn")
        services.make_move(game.id, w, "e2e4", 0, request_id="r1")
        again = services.make_move(game.id, w, "e2e4", 0, request_id="r1")
        self.assertTrue(again.duplicate)
        game.refresh_from_db()
        self.assertEqual(game.ply, 1)
        with self.assertRaises(services.GameError) as ctx:
            services.make_move(game.id, b, "e7e5", 0)  # stale position version
        self.assertEqual(ctx.exception.code, "stale")

    def test_outsider_cannot_move_or_resign(self):
        game, _, w, b = active_game()
        c = Player.objects.create(display_name="C")
        for call in (lambda: services.make_move(game.id, c, "e2e4", 0),
                     lambda: services.resign(game.id, c),
                     lambda: services.claim_draw(game.id, c)):
            with self.assertRaises(services.GameError) as ctx:
                call()
            self.assertEqual(ctx.exception.code, "not_a_player")


class RoomViewTests(TestCase):
    def test_full_http_flow_two_browsers(self):
        alice, bob, carol = Client(), Client(), Client()
        r = alice.post(reverse("games:create"), {"time_control": "3+2", "color": "white", "display_name": "Alice"})
        self.assertEqual(r.status_code, 302)
        room_url = r["Location"]
        self.assertContains(alice.get(room_url), "Send this link to your opponent")

        self.assertContains(bob.get(room_url), "Join game")
        token = room_url.strip("/").split("/")[-1]
        r = bob.post(reverse("games:join", args=[token]), {"display_name": "Bob"})
        self.assertEqual(r.status_code, 302)
        self.assertContains(bob.get(room_url), 'id="board"')

        r = carol.get(room_url)
        self.assertEqual(r.status_code, 403)
        r = carol.post(reverse("games:join", args=[token]), {"display_name": "Carol"})
        self.assertEqual(r.status_code, 409)

        game = Game.objects.get()
        self.assertEqual((game.white.display_name, game.black.display_name), ("Alice", "Bob"))

    def test_creating_needs_a_name(self):
        for name in ["", "   ", "\u200b\u200b"]:
            for speed in [{"time_control": "3+2", "color": "white"}, {"quick": "3+2"}]:
                with self.subTest(name=name, speed=speed):
                    r = self.client.post(reverse("games:create"), {**speed, "display_name": name})
                    self.assertContains(r, "Please enter your name.</li>", status_code=400)
        self.assertEqual((Game.objects.count(), Player.objects.count()), (0, 0))

    def test_quick_start_uses_the_name_and_its_own_speed(self):
        r = self.client.post(reverse("games:create"), {"time_control": "5+0", "color": "white",
                                                       "display_name": "Alice", "quick": "1+0"})
        self.assertEqual(r.status_code, 302)
        game = Game.objects.get()
        self.assertEqual((game.time_control, game.creator.display_name), ("1+0", "Alice"))

    def test_joining_needs_a_name(self):
        game, token = services.create_game(make_players(1)[0], "5+0", "white")
        url = reverse("games:join", args=[token])
        r = self.client.post(url, {"display_name": " "})
        self.assertContains(r, "Please enter your name.</li>", status_code=400)
        game.refresh_from_db()
        self.assertEqual((game.status, game.black), (GameStatus.WAITING, None))
        self.assertEqual(self.client.post(url, {"display_name": "Bob"}).status_code, 302)
        # Pressing Join again without a name just goes back to the board.
        self.assertRedirects(self.client.post(url), reverse("games:room", args=[token]))

    def test_name_is_remembered_for_the_next_game(self):
        self.client.post(reverse("games:create"), {"quick": "5+0", "display_name": "Alice"})
        self.assertContains(self.client.get(reverse("home")), 'value="Alice"')

    def test_admin_login_does_not_change_the_player(self):
        r = self.client.post(reverse("games:create"), {"quick": "5+0", "display_name": "Alice"})
        self.client.force_login(User.objects.create_superuser("boss"))
        self.assertContains(self.client.get(r["Location"]), 'id="board"')

    def test_invalid_link(self):
        r = self.client.get(reverse("games:room", args=["not-a-real-token-at-all-xxxxxxxx"]))
        self.assertEqual(r.status_code, 404)

    def test_create_requires_csrf(self):
        c = Client(enforce_csrf_checks=True)
        r = c.post(reverse("games:create"), {"time_control": "3+2", "color": "white"})
        self.assertEqual(r.status_code, 403)

    def test_display_name_is_escaped(self):
        c = Client()
        r = c.post(reverse("games:create"), {"time_control": "3+2", "color": "white",
                                             "display_name": "<script>x</script>"})
        page = Client().get(r["Location"])
        self.assertNotContains(page, "<script>x</script>")
        self.assertContains(page, "&lt;script&gt;x&lt;/script&gt;")

    def test_create_is_rate_limited(self):
        with self.settings(CHESS_RATE_LIMITS={"create_game": (2, 60), "join_game": (20, 60)}):
            for _ in range(2):
                self.client.post(reverse("games:create"), {"time_control": "3+2", "color": "white", "display_name": "A"})
            r = self.client.post(reverse("games:create"), {"time_control": "3+2", "color": "white", "display_name": "A"})
            self.assertEqual(r["Location"], reverse("home"))
        self.assertEqual(Game.objects.count(), 2)


@skipUnless(connection.vendor == "postgresql", "row locking needs PostgreSQL")
class ConcurrencyTests(TransactionTestCase):
    """Real races against PostgreSQL row locks, using threads with separate connections."""

    def _race(self, funcs):
        barrier = threading.Barrier(len(funcs))
        results = [None] * len(funcs)

        def run(i, f):
            try:
                barrier.wait()
                results[i] = ("ok", f())
            except services.GameError as exc:
                results[i] = ("err", exc.code)
            finally:
                connections.close_all()

        threads = [threading.Thread(target=run, args=(i, f)) for i, f in enumerate(funcs)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return results

    def test_concurrent_joins_assign_one_seat(self):
        a, *others = make_players(9)
        game, _ = services.create_game(a, "unlimited", "white")
        results = self._race([lambda p=p: services.join_game(game.id, p) for p in others])
        self.assertEqual(sum(1 for r in results if r[0] == "ok"), 1)
        game.refresh_from_db()
        self.assertIn(game.black, others)

    def test_simultaneous_moves_apply_once(self):
        game, _, w, b = active_game()
        results = self._race([lambda u=u: services.make_move(game.id, w, u, 0) for u in
                              ["e2e4", "d2d4", "c2c4", "g1f3"]])
        self.assertEqual(sum(1 for r in results if r[0] == "ok"), 1)
        self.assertTrue(all(r == ("err", "stale") for r in results if r[0] == "err"))
        game.refresh_from_db()
        self.assertEqual(game.ply, 1)
        self.assertEqual(game.moves.count(), 1)


class LogRedactionTests(TestCase):
    def test_tokens_are_redacted(self):
        from config.logfilters import redact
        self.assertEqual(redact("GET /game/AbC123xyz_-987654321/join/ 302"), "GET /game/[redacted]/join/ 302")
        self.assertEqual(redact("POST /game/new/ 302"), "POST /game/new/ 302")

    def test_request_log_does_not_contain_token(self):
        with self.assertLogs("django.request", level="WARNING") as logs:
            self.client.get(reverse("games:room", args=["secret-token-should-not-appear"]))
        from config.logfilters import RedactInviteTokens
        f = RedactInviteTokens()
        for record in logs.records:
            f.filter(record)
            self.assertNotIn("secret-token-should-not-appear", record.getMessage())
