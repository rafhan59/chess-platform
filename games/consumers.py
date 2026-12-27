"""WebSocket endpoint for one game: /ws/game/<game_id>/

Inbound messages (JSON):
  {"type": "move", "uci": "e2e4", "ply": 0, "request_id": "abc"}
  {"type": "resign"}
  {"type": "claim_draw"}
  {"type": "flag"}                      -> the client's clock shows zero; server checks
  {"type": "sync"}                      -> server replies with game_state
  {"type": "voice", "kind": ..., "peer": "<page id>", "to": "<page id>", "data": {...}}
                                        -> voice call set-up, passed to the other player as is
                                           (kind "config" is answered with voice_config)

Outbound messages (JSON): {"type": <event>, ...}
  game_state, game_started, move_made, game_over, game_cancelled,
  player_connected, player_present, player_disconnected, error {code, message},
  voice {color, kind, peer, to, data}, voice_config {ice_servers}

Who is speaking is decided by the session/user on the connection, never by the payload.
Business rules live in games.services; this class only translates messages.
"""
import asyncio
import time
import uuid

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings

from accounts.identity import player_from_scope

from . import services, voice
from .broadcast import group_name
from .models import Game, GameStatus

RATE_LIMIT_MESSAGES = 10  # per connection
RATE_LIMIT_WINDOW = 2.0  # seconds
VOICE_RATE_LIMIT_MESSAGES = 30  # counted apart, so setting up a call never blocks a move
VOICE_KINDS = ("join", "here", "leave", "mute", "offer", "answer", "ice")
CLOSE_FORBIDDEN = 4403
CLOSE_NOT_FOUND = 4404


class GameConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.player = None
        self.color = None
        self.group = None
        self._flag_timer = None
        try:
            self.game_id = uuid.UUID(self.scope["url_route"]["kwargs"]["game_id"])
        except ValueError:
            return await self._refuse(CLOSE_NOT_FOUND)
        self.player, self.color = await self._load_seat()
        if self.color is None:
            return await self._refuse(CLOSE_FORBIDDEN)
        self.group = group_name(self.game_id)
        self._windows = {}  # rate limiter: bucket -> [window start, messages so far]
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        await self.send_state("game_state")
        await self.channel_layer.group_send(
            self.group, {"type": "game.event", "event": "player_connected", "payload": {"color": self.color}}
        )

    async def _refuse(self, code):
        # Accept first: a close sent before the handshake reaches browsers as code 1006,
        # and the page would keep reconnecting instead of showing "no access".
        await self.accept()
        await self.close(code=code)

    async def disconnect(self, code):
        if self._flag_timer:
            self._flag_timer.cancel()
        if self.group:
            await self.channel_layer.group_send(
                self.group,
                {"type": "game.event", "event": "player_disconnected", "payload": {"color": self.color},
                 "channel": self.channel_name},
            )
            await self.channel_layer.group_discard(self.group, self.channel_name)

    # ---- inbound

    async def receive(self, text_data=None, bytes_data=None, **kwargs):
        if bytes_data is not None or text_data is None:
            return await self.send_error("bad_request", "Only text JSON messages are accepted.")
        size = len(text_data.encode("utf-8"))
        if size > settings.CHESS_WS_MAX_VOICE_BYTES:
            return await self.send_error("too_large", "Message too large.")
        try:
            content = await self.decode_json(text_data)
        except ValueError:
            content = None
        is_voice = isinstance(content, dict) and content.get("type") == "voice"
        if size > settings.CHESS_WS_MAX_MESSAGE_BYTES and not is_voice:
            return await self.send_error("too_large", "Message too large.")
        if not (self._allow("voice", VOICE_RATE_LIMIT_MESSAGES) if is_voice else self._allow()):
            return await self.send_error("rate_limited", "Too many messages. Slow down.")
        if content is None:
            return await self.send_error("bad_request", "Malformed JSON.")
        if not isinstance(content, dict):
            return await self.send_error("bad_request", "Expected a JSON object.")
        await self.receive_json(content)

    async def receive_json(self, content, **kwargs):
        kind = content.get("type")
        if kind == "move":
            uci, ply, request_id = content.get("uci"), content.get("ply"), content.get("request_id", "")
            if not isinstance(uci, str) or not isinstance(ply, int) or isinstance(ply, bool) \
                    or not isinstance(request_id, str):
                return await self.send_error("bad_request", "Move needs 'uci' (string) and 'ply' (integer).")
            await self._run(self._move, uci, ply, request_id)
        elif kind == "resign":
            await self._run(self._resign)
        elif kind == "claim_draw":
            await self._run(self._claim_draw)
        elif kind == "set_style":
            piece_set, board_style = content.get("piece_set"), content.get("board_style")
            if not all(v is None or isinstance(v, str) for v in (piece_set, board_style)):
                return await self.send_error("bad_request", "Style values must be strings.")
            await self._run(self._set_style, piece_set, board_style)
        elif kind == "flag":
            await self._check_flag()
            await self.send_state("game_state")
        elif kind == "sync":
            await self.send_state("game_state")
        elif kind == "voice":
            await self._voice(content)
        else:
            await self.send_error("unknown_type", "Unknown message type.")

    async def _run(self, func, *args):
        try:
            await func(*args)
        except services.GameError as exc:
            await self.send_error(exc.code, exc.message)
            if exc.code == "stale":
                await self.send_state("game_state")

    async def _move(self, uci, ply, request_id):
        result = await database_sync_to_async(services.make_move)(
            self.game_id, self.player, uci, ply, request_id
        )
        if result.duplicate:
            await self.send_state("game_state")
            return
        if result.timed_out:
            await self._broadcast_state("game_over")
            return
        await self._broadcast_state("move_made", {"move": {
            "ply": result.move.ply, "uci": result.move.uci, "san": result.move.san,
        }})
        if result.game.status == GameStatus.COMPLETED:
            await self._broadcast_state("game_over")

    async def _resign(self):
        await database_sync_to_async(services.resign)(self.game_id, self.player)
        await self._broadcast_state("game_over")

    async def _claim_draw(self):
        await database_sync_to_async(services.claim_draw)(self.game_id, self.player)
        await self._broadcast_state("game_over")

    async def _check_flag(self):
        if await database_sync_to_async(services.check_flag)(self.game_id):
            await self._broadcast_state("game_over")

    def _schedule_flag_check(self, state):
        """Wake up when the running clock should reach zero, so a game ends on time even
        if nobody moves and both pages are idle. Every connection does this; the row
        lock in check_flag makes sure only one of them ends the game."""
        if self._flag_timer:
            self._flag_timer.cancel()
            self._flag_timer = None
        clock = state.get("clock")
        if state.get("status") != GameStatus.ACTIVE or not clock or not clock.get("running"):
            return
        left = clock[f"{clock['running']}_ms"] / 1000

        async def wait_then_check():
            await asyncio.sleep(max(0, left) + 0.05)
            self._flag_timer = None
            await self._check_flag()
        self._flag_timer = asyncio.create_task(wait_then_check())

    async def _set_style(self, piece_set, board_style):
        game = await database_sync_to_async(services.set_style)(
            self.game_id, self.player, piece_set, board_style)
        await self.channel_layer.group_send(self.group, {
            "type": "game.event", "event": "style_changed",
            "payload": {"piece_set": game.piece_set, "board_style": game.board_style}})

    async def _voice(self, content):
        """Pass a voice call set-up message on. The sound itself never comes through here."""
        kind, peer, to = content.get("kind"), content.get("peer"), content.get("to", "")
        data = content.get("data") or {}
        if kind == "config":
            servers = await sync_to_async(voice.ice_servers, thread_sensitive=False)()
            return await self.send_json({"type": "voice_config", "ice_servers": servers})
        if kind not in VOICE_KINDS or not isinstance(data, dict) \
                or not all(isinstance(v, str) and len(v) <= 64 for v in (peer, to)):
            return await self.send_error("bad_request", "Bad voice message.")
        await self.channel_layer.group_send(self.group, {
            "type": "game.event", "event": "voice", "channel": self.channel_name,
            "payload": {"color": self.color, "kind": kind, "peer": peer, "to": to, "data": data}})

    # ---- outbound

    async def _broadcast_state(self, event, extra=None):
        state = await self._state()
        state.pop("you", None)
        if extra:
            state.update(extra)
        await self.channel_layer.group_send(self.group, {"type": "game.event", "event": event, "payload": state})

    async def game_event(self, message):
        """Handler for group messages of type 'game.event'."""
        event, payload = message["event"], dict(message.get("payload") or {})
        if event == "voice" and (
                message.get("channel") == self.channel_name
                or (payload["color"] == self.color and payload["kind"] != "join")):
            # For the other player only. A player's own other tabs just hear about "join",
            # so a call that moves to a new tab ends in the old one.
            return
        if event == "game_started":
            # Sent from the join view with no payload: every client reloads its own view.
            return await self.send_state("game_started")
        if event == "player_connected" and payload.get("color") != self.color:
            # Tell the newcomer we are here too (answers are not answered again).
            await self.channel_layer.group_send(self.group, {
                "type": "game.event", "event": "player_present", "payload": {"color": self.color}})
        if event == "player_disconnected" and payload.get("color") == self.color \
                and message.get("channel") != self.channel_name:
            # Another tab of this same player closed (or an old tab of a reload went
            # away late). This one is still here, so say so again.
            await self.channel_layer.group_send(self.group, {
                "type": "game.event", "event": "player_present", "payload": {"color": self.color}})
        if "clock" in payload:
            self._schedule_flag_check(payload)
        payload["you"] = self.color
        await self.send_json({"type": event, **payload})

    async def send_state(self, event):
        state = await self._state()
        self._schedule_flag_check(state)
        await self.send_json({"type": event, **state})

    async def send_error(self, code, message):
        await self.send_json({"type": "error", "code": code, "message": message})

    # ---- helpers

    def _allow(self, bucket="game", limit=RATE_LIMIT_MESSAGES):
        now = time.monotonic()
        window = self._windows.setdefault(bucket, [now, 0])
        if now - window[0] > RATE_LIMIT_WINDOW:
            window[:] = [now, 0]
        window[1] += 1
        return window[1] <= limit

    @database_sync_to_async
    def _load_seat(self):
        player = player_from_scope(self.scope)
        if player is None:
            return None, None
        game = Game.objects.filter(pk=self.game_id).first()
        if game is None:
            return player, None
        return player, game.color_of(player)

    @database_sync_to_async
    def _state(self):
        game = Game.objects.select_related("white", "black").get(pk=self.game_id)
        return services.game_state(game, self.player)
