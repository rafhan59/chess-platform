"""WebSocket tests using Channels' WebsocketCommunicator."""
from asgiref.sync import sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.test import TransactionTestCase

from accounts.models import Player
from config.asgi import application
from games import services
from games.models import GameStatus
from games.routing import websocket_urlpatterns

from .helpers import active_game, make_players


def app_as(player):
    """The game routes with the given player's session, bypassing cookies/origin."""
    inner = URLRouter(websocket_urlpatterns)

    async def app(scope, receive, send):
        session = {"player_id": str(player.id)} if player else {}
        return await inner(dict(scope, session=session, user=AnonymousUser()), receive, send)
    return app


async def connect(player, game):
    comm = WebsocketCommunicator(app_as(player), f"/ws/game/{game.id}/")
    connected, code = await comm.connect()
    return comm, connected, code


async def close_code(comm, ok):
    """Refused connections are accepted and then closed at once, so browsers see the
    real close code (a close before the handshake shows up as 1006)."""
    if not ok:
        return None
    out = await comm.receive_output(timeout=3)
    assert out["type"] == "websocket.close", out
    return out.get("code")


async def receive_until(comm, type_):
    while True:
        msg = await comm.receive_json_from(timeout=3)
        if msg["type"] == type_:
            return msg


class ConsumerTests(TransactionTestCase):
    async def _setup(self):
        return await sync_to_async(active_game)()

    async def test_both_players_receive_the_same_accepted_move(self):
        game, _, w, b = await self._setup()
        cw, ok_w, _ = await connect(w, game)
        cb, ok_b, _ = await connect(b, game)
        self.assertTrue(ok_w and ok_b)
        state = await receive_until(cw, "game_state")
        self.assertEqual((state["you"], state["ply"], state["status"]), ("white", 0, "active"))

        await cw.send_json_to({"type": "move", "uci": "e2e4", "ply": 0, "request_id": "a"})
        mw = await receive_until(cw, "move_made")
        mb = await receive_until(cb, "move_made")
        self.assertEqual(mw["move"], mb["move"])
        self.assertEqual(mw["move"]["san"], "e4")
        self.assertEqual(mb["fen"], mw["fen"])
        self.assertEqual(mb["you"], "black")
        await cw.disconnect()
        await cb.disconnect()

    async def test_out_of_turn_illegal_stale_and_forged_fields(self):
        game, _, w, b = await self._setup()
        cb, _, _ = await connect(b, game)
        await receive_until(cb, "game_state")
        # Black tries to move first, and tries to pass itself off as white.
        await cb.send_json_to({"type": "move", "uci": "e2e4", "ply": 0, "color": "white", "player": str(w.id)})
        err = await receive_until(cb, "error")
        self.assertEqual(err["code"], "not_your_turn")
        await cb.send_json_to({"type": "move", "uci": "e2e4", "ply": "0"})
        self.assertEqual((await receive_until(cb, "error"))["code"], "bad_request")
        self.assertEqual(await sync_to_async(lambda: services.Game.objects.get(pk=game.pk).ply)(), 0)
        await cb.disconnect()

    async def test_duplicate_request_id_applies_once(self):
        game, _, w, b = await self._setup()
        cw, _, _ = await connect(w, game)
        await receive_until(cw, "game_state")
        for _ in range(2):
            await cw.send_json_to({"type": "move", "uci": "e2e4", "ply": 0, "request_id": "same"})
        seen = set()
        while not {"move_made", "game_state"} <= seen:  # order depends on the channel layer
            seen.add((await cw.receive_json_from(timeout=3))["type"])
        ply = await sync_to_async(lambda: services.Game.objects.get(pk=game.pk).ply)()
        self.assertEqual(ply, 1)
        await cw.disconnect()

    async def test_outsider_and_anonymous_are_refused(self):
        game, _, w, b = await self._setup()
        (c,) = await sync_to_async(make_players)(1)
        comm, ok, _ = await connect(c, game)
        self.assertEqual(await close_code(comm, ok), 4403)
        comm, ok, _ = await connect(None, game)
        self.assertEqual(await close_code(comm, ok), 4403)

    async def test_reconnect_restores_state(self):
        game, _, w, b = await self._setup()
        cw, _, _ = await connect(w, game)
        await receive_until(cw, "game_state")
        await cw.send_json_to({"type": "move", "uci": "d2d4", "ply": 0})
        await receive_until(cw, "move_made")
        await cw.disconnect()
        cw2, ok, _ = await connect(w, game)
        state = await receive_until(cw2, "game_state")
        self.assertEqual(state["ply"], 1)
        self.assertEqual([m["san"] for m in state["moves"]], ["d4"])
        await cw2.disconnect()

    async def test_resign_broadcasts_game_over(self):
        game, _, w, b = await self._setup()
        cw, _, _ = await connect(w, game)
        cb, _, _ = await connect(b, game)
        await cb.send_json_to({"type": "resign"})
        over = await receive_until(cw, "game_over")
        self.assertEqual((over["result"], over["termination"]), ("1-0", "resignation"))
        await cw.disconnect()
        await cb.disconnect()

    async def test_malformed_and_oversized_messages(self):
        game, _, w, b = await self._setup()
        cw, _, _ = await connect(w, game)
        await receive_until(cw, "game_state")
        await cw.send_to(text_data="{not json")
        self.assertEqual((await receive_until(cw, "error"))["code"], "bad_request")
        await cw.send_to(text_data='{"type":"sync","pad":"' + "x" * 5000 + '"}')
        self.assertEqual((await receive_until(cw, "error"))["code"], "too_large")
        await cw.send_json_to([1, 2])
        self.assertEqual((await receive_until(cw, "error"))["code"], "bad_request")
        await cw.disconnect()

    async def test_rate_limit(self):
        game, _, w, b = await self._setup()
        cw, _, _ = await connect(w, game)
        await receive_until(cw, "game_state")
        for _ in range(15):
            await cw.send_json_to({"type": "sync"})
        await receive_until(cw, "error")
        await cw.disconnect()


class FullStackSocketTests(TransactionTestCase):
    """Through the real ASGI app: session cookie auth and Origin checking."""

    def _session_cookie_for(self, player):
        s = SessionStore()
        s["player_id"] = str(player.id)
        s.create()
        return s.session_key

    async def _open(self, game, cookie, origin=b"http://localhost"):
        headers = [(b"origin", origin), (b"host", b"localhost")]
        if cookie:
            headers.append((b"cookie", f"{settings.SESSION_COOKIE_NAME}={cookie}".encode()))
        comm = WebsocketCommunicator(application, f"/ws/game/{game.id}/", headers=headers)
        ok, code = await comm.connect()
        return comm, ok, code

    async def test_session_cookie_grants_seat(self):
        game, _, w, b = await sync_to_async(active_game)()
        cookie = await sync_to_async(self._session_cookie_for)(w)
        comm, ok, _ = await self._open(game, cookie)
        self.assertTrue(ok)
        state = await receive_until(comm, "game_state")
        self.assertEqual(state["you"], "white")
        await comm.disconnect()

    async def test_foreign_origin_rejected(self):
        game, _, w, b = await sync_to_async(active_game)()
        cookie = await sync_to_async(self._session_cookie_for)(w)
        _, ok, _ = await self._open(game, cookie, origin=b"https://evil.example")
        self.assertFalse(ok)

    async def test_no_cookie_rejected(self):
        game, _, w, b = await sync_to_async(active_game)()
        comm, ok, _ = await self._open(game, None)
        self.assertEqual(await close_code(comm, ok), 4403)

    async def test_completed_game_rejects_moves(self):
        game, _, w, b = await sync_to_async(active_game)()
        await sync_to_async(services.resign)(game.id, b)
        cookie = await sync_to_async(self._session_cookie_for)(w)
        comm, ok, _ = await self._open(game, cookie)
        state = await receive_until(comm, "game_state")
        self.assertEqual(state["status"], GameStatus.COMPLETED)
        await comm.send_json_to({"type": "move", "uci": "e2e4", "ply": 0})
        self.assertEqual((await receive_until(comm, "error"))["code"], "not_active")
        await comm.disconnect()


class PresenceTests(TransactionTestCase):
    async def test_closing_a_second_tab_keeps_the_player_online(self):
        game, _, w, b = await sync_to_async(active_game)()
        cb, _, _ = await connect(b, game)
        await receive_until(cb, "game_state")
        tab1, _, _ = await connect(w, game)
        tab2, _, _ = await connect(w, game)
        await receive_until(tab1, "game_state")
        await receive_until(tab2, "game_state")
        await tab2.disconnect()
        while (await receive_until(cb, "player_disconnected"))["color"] != "white":
            pass
        while (await receive_until(cb, "player_present"))["color"] != "white":
            pass  # tab1 answers that White is still here
        await tab1.disconnect()
        await cb.disconnect()


class ClockSocketTests(TransactionTestCase):
    async def test_server_ends_the_game_when_a_clock_runs_out(self):
        from datetime import timedelta
        from django.utils import timezone
        game, _, w, b = await sync_to_async(active_game)(time_control="1+0")

        def setup():
            from .helpers import play
            g = play(game, w, b, ["e2e4", "e7e5"])
            # White's clock started 59.8 s ago: 0.2 s left.
            services.Game.objects.filter(pk=g.pk).update(
                clock_updated_at=timezone.now() - timedelta(milliseconds=59800))
        await sync_to_async(setup)()
        cb, _, _ = await connect(b, game)
        state = await receive_until(cb, "game_state")
        self.assertEqual(state["clock"]["running"], "white")
        over = await receive_until(cb, "game_over")  # nobody sends anything
        self.assertEqual((over["result"], over["termination"]), ("0-1", "timeout"))
        self.assertEqual(over["clock"]["white_ms"], 0)
        await cb.disconnect()
