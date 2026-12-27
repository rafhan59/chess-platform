"""Voice chat: passing call set-up messages between the players, relay settings, local https."""
import io
import json
import tempfile
from pathlib import Path
from unittest import mock

from asgiref.sync import sync_to_async
from cryptography import x509
from django.core.cache import cache
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.urls import reverse

from games import voice
from games.management.commands import runserver_lan

from .helpers import active_game
from .test_consumers import connect, receive_until


def voice_msg(kind, **extra):
    return {"type": "voice", "kind": kind, "peer": "page-1", **extra}


class VoiceSocketTests(TransactionTestCase):
    async def _open(self, player, game):
        comm, ok, _ = await connect(player, game)
        self.assertTrue(ok)
        await receive_until(comm, "game_state")
        return comm

    async def _no_voice(self, comm):
        """Nothing about voice reached `comm`: the answer to a sync comes first."""
        await comm.send_json_to({"type": "sync"})
        while (msg := await comm.receive_json_from(timeout=3))["type"] != "game_state":
            self.assertNotEqual(msg["type"], "voice")

    async def test_setup_messages_reach_only_the_opponent(self):
        game, _, w, b = await sync_to_async(active_game)()
        cw, cb = await self._open(w, game), await self._open(b, game)
        sdp = "v=0\r\n" + "a=x\r\n" * 1000  # bigger than a game message may be
        # A forged colour is ignored: the seat comes from the session.
        await cw.send_json_to(voice_msg("offer", to="page-2", color="black", data={"sdp": sdp}))
        msg = await receive_until(cb, "voice")
        self.assertEqual((msg["color"], msg["kind"], msg["peer"], msg["to"]), ("white", "offer", "page-1", "page-2"))
        self.assertEqual(msg["data"]["sdp"], sdp)
        await self._no_voice(cw)
        await cw.disconnect()
        await cb.disconnect()

    async def test_other_tab_of_the_same_player_only_hears_join(self):
        game, _, w, b = await sync_to_async(active_game)()
        tab1, tab2 = await self._open(w, game), await self._open(w, game)
        await tab1.send_json_to(voice_msg("mute"))
        await tab1.send_json_to(voice_msg("join"))
        self.assertEqual((await receive_until(tab2, "voice"))["kind"], "join")
        await tab1.disconnect()
        await tab2.disconnect()

    async def test_bad_messages_are_refused(self):
        game, _, w, b = await sync_to_async(active_game)()
        cw = await self._open(w, game)
        for bad in (voice_msg("shout"), {"type": "voice", "kind": "join"}, voice_msg("ice", data=[1]),
                    voice_msg("join", to="x" * 65), voice_msg(["join"])):
            await cw.send_json_to(bad)
            self.assertEqual((await receive_until(cw, "error"))["code"], "bad_request")
        await cw.send_json_to(voice_msg("offer", data={"sdp": "x" * 20000}))
        self.assertEqual((await receive_until(cw, "error"))["code"], "too_large")
        await cw.disconnect()

    async def test_call_setup_does_not_use_up_the_move_limit(self):
        game, _, w, b = await sync_to_async(active_game)()
        cw = await self._open(w, game)
        for _ in range(25):
            await cw.send_json_to(voice_msg("ice"))
        await cw.send_json_to({"type": "move", "uci": "e2e4", "ply": 0})
        self.assertEqual((await receive_until(cw, "move_made"))["move"]["san"], "e4")
        for _ in range(10):
            await cw.send_json_to(voice_msg("ice"))
        self.assertEqual((await receive_until(cw, "error"))["code"], "rate_limited")
        await cw.disconnect()

    @override_settings(VOICE_STUN_URLS=["stun:s.example"], TURN_URLS=["turn:t.example"],
                       TURN_USERNAME="u", TURN_CREDENTIAL="c", CLOUDFLARE_TURN_KEY_ID="")
    async def test_config_lists_the_servers(self):
        game, _, w, b = await sync_to_async(active_game)()
        cw = await self._open(w, game)
        await cw.send_json_to({"type": "voice", "kind": "config"})
        self.assertEqual((await receive_until(cw, "voice_config"))["ice_servers"], [
            {"urls": ["stun:s.example"]},
            {"urls": ["turn:t.example"], "username": "u", "credential": "c"}])
        await cw.disconnect()


@override_settings(VOICE_STUN_URLS=[], TURN_URLS=[], CLOUDFLARE_TURN_KEY_ID="key", CLOUDFLARE_TURN_API_TOKEN="token")
class CloudflareTurnTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_credentials_are_fetched_once(self):
        servers = [{"urls": ["turn:turn.cloudflare.com:3478"], "username": "u", "credential": "c"}]
        with mock.patch("urllib.request.urlopen",
                        side_effect=lambda *a, **k: io.BytesIO(json.dumps({"iceServers": servers}).encode())) as call:
            self.assertEqual(voice.ice_servers(), servers)
            self.assertEqual(voice.ice_servers(), servers)
        self.assertEqual(call.call_count, 1)
        request = call.call_args.args[0]
        self.assertIn("/turn/keys/key/credentials/", request.full_url)
        self.assertEqual(request.get_header("Authorization"), "Bearer token")

    def test_calls_go_on_without_the_relay_when_cloudflare_is_down(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("down")), self.assertLogs("games.voice"):
            self.assertEqual(voice.ice_servers(), [])


class VoicePageTests(TransactionTestCase):
    def _page(self):
        room = self.client.post(reverse("games:create"), {
            "display_name": "Ann", "time_control": "unlimited", "color": "white"})["Location"]
        return self.client.get(room)

    def test_page_links_to_https_only_under_runserver_lan(self):
        self.assertContains(self._page(), '"httpsPort": 0}')
        with override_settings(LOCAL_HTTPS_PORT=8443):
            self.assertContains(self._page(), '"httpsPort": 8443}')


class LanCertificateTests(SimpleTestCase):
    def test_certificate_is_reused_until_the_address_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "certs"
            cert, key = runserver_lan.ensure_certificate(["localhost", "192.168.0.87"], folder)
            first = cert.read_bytes()
            names = x509.load_pem_x509_certificate(first).extensions.get_extension_for_class(
                x509.SubjectAlternativeName).value
            self.assertEqual([str(ip) for ip in names.get_values_for_type(x509.IPAddress)], ["192.168.0.87"])
            runserver_lan.ensure_certificate(["192.168.0.87"], folder)
            self.assertEqual(cert.read_bytes(), first)
            runserver_lan.ensure_certificate(["192.168.0.90"], folder)
            self.assertNotEqual(cert.read_bytes(), first)

    def test_windows_paths_survive_twisted_endpoint_syntax(self):
        from twisted.internet.endpoints import _parse
        args, _ = _parse("ssl:" + runserver_lan._escape(r"H:\Chess Django\.certs\lan.key"))
        self.assertEqual(args[1], r"H:\Chess Django\.certs\lan.key")
