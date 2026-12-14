"""WebSocket endpoint for one game: /ws/game/<game_id>/

Inbound messages (JSON):
  {"type": "move", "uci": "e2e4", "ply": 0, "request_id": "abc"}
  {"type": "resign"}
  {"type": "claim_draw"}
  {"type": "sync"}                      -> server replies with game_state

Outbound messages (JSON): {"type": <event>, ...}
  game_state, game_started, move_made, game_over, game_cancelled,
  player_connected, player_present, player_disconnected, error {code, message}

Who is speaking is decided by the session/user on the connection, never by the payload.
Business rules live in games.services; this class only translates messages.
"""
import time
import uuid

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings

from accounts.identity import player_from_scope

from . import services
from .broadcast import group_name
from .models import Game, GameStatus

RATE_LIMIT_MESSAGES = 10  # per connection
RATE_LIMIT_WINDOW = 2.0  # seconds
CLOSE_FORBIDDEN = 4403
CLOSE_NOT_FOUND = 4404


class GameConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.player = None
        self.color = None
        self.group = None
        try:
            self.game_id = uuid.UUID(self.scope["url_route"]["kwargs"]["game_id"])
        except ValueError:
            await self.close(code=CLOSE_NOT_FOUND)
            return
        self.player, self.color = await self._load_seat()
        if self.color is None:
            await self.close(code=CLOSE_FORBIDDEN)
            return
        self.group = group_name(self.game_id)
        self._window_start = time.monotonic()
        self._window_count = 0
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        await self.send_state("game_state")
        await self.channel_layer.group_send(
            self.group, {"type": "game.event", "event": "player_connected", "payload": {"color": self.color}}
        )

    async def disconnect(self, code):
        if self.group:
            await self.channel_layer.group_send(
                self.group,
                {"type": "game.event", "event": "player_disconnected", "payload": {"color": self.color}},
            )
            await self.channel_layer.group_discard(self.group, self.channel_name)

    # ---- inbound

    async def receive(self, text_data=None, bytes_data=None, **kwargs):
        if bytes_data is not None or text_data is None:
            return await self.send_error("bad_request", "Only text JSON messages are accepted.")
        if len(text_data.encode("utf-8")) > settings.CHESS_WS_MAX_MESSAGE_BYTES:
            return await self.send_error("too_large", "Message too large.")
        if not self._allow():
            return await self.send_error("rate_limited", "Too many messages. Slow down.")
        try:
            content = await self.decode_json(text_data)
        except ValueError:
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
        elif kind == "sync":
            await self.send_state("game_state")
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

    async def _set_style(self, piece_set, board_style):
        game = await database_sync_to_async(services.set_style)(
            self.game_id, self.player, piece_set, board_style)
        await self.channel_layer.group_send(self.group, {
            "type": "game.event", "event": "style_changed",
            "payload": {"piece_set": game.piece_set, "board_style": game.board_style}})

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
        if event == "game_started":
            # Sent from the join view with no payload: every client reloads its own view.
            return await self.send_state("game_started")
        if event == "player_connected" and payload.get("color") != self.color:
            # Tell the newcomer we are here too (answers are not answered again).
            await self.channel_layer.group_send(self.group, {
                "type": "game.event", "event": "player_present", "payload": {"color": self.color}})
        payload["you"] = self.color
        await self.send_json({"type": event, **payload})

    async def send_state(self, event):
        state = await self._state()
        await self.send_json({"type": event, **state})

    async def send_error(self, code, message):
        await self.send_json({"type": "error", "code": code, "message": message})

    # ---- helpers

    def _allow(self):
        now = time.monotonic()
        if now - self._window_start > RATE_LIMIT_WINDOW:
            self._window_start, self._window_count = now, 0
        self._window_count += 1
        return self._window_count <= RATE_LIMIT_MESSAGES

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
