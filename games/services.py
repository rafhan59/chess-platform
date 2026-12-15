"""Game business logic. Views and WebSocket consumers call these functions; they do
not touch models directly. Every state change runs in a transaction that locks the
game row (SELECT ... FOR UPDATE on PostgreSQL) so two requests cannot both act on the
same position or seat.
"""
from django.utils.translation import gettext as _
import random
from dataclasses import dataclass
from datetime import timedelta

import chess
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import rules, timecontrols, tokens
from .models import Color, Game, GameEvent, GameStatus, Move, Termination


class GameError(Exception):
    """A safe, user-facing error with a machine-readable code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class MoveResult:
    game: Game
    move: Move | None
    duplicate: bool = False
    timed_out: bool = False  # the mover's clock had already run out: the game is over


# ---------------------------------------------------------------- rooms

def create_game(creator, time_control_key=timecontrols.DEFAULT_KEY, color="random"):
    tc = timecontrols.get(time_control_key)
    if tc is None:
        raise GameError("bad_time_control", _("Unknown time control."))
    if color not in ("white", "black", "random"):
        raise GameError("bad_color", _("Choose white, black or random."))
    if color == "random":
        color = random.choice(["white", "black"])

    raw_token = tokens.new_token()
    base_ms = tc.base_seconds * 1000 if tc.base_seconds is not None else None
    with transaction.atomic():
        game = Game.objects.create(
            invite_token_hash=tokens.hash_token(raw_token),
            creator=creator,
            white=creator if color == "white" else None,
            black=creator if color == "black" else None,
            time_control=tc.key,
            base_seconds=tc.base_seconds,
            increment_seconds=tc.increment_seconds,
            white_time_ms=base_ms,
            black_time_ms=base_ms,
            expires_at=timezone.now() + timedelta(hours=settings.CHESS_INVITE_TTL_HOURS),
        )
        GameEvent.objects.create(game=game, type=GameEvent.Type.CREATED, actor=creator,
                                 data={"time_control": tc.key, "creator_color": color})
    return game, raw_token


def find_game_by_token(raw_token):
    if not tokens.looks_like_token(raw_token):
        return None
    game = (Game.objects.select_related("white", "black", "creator")
            .filter(invite_token_hash=tokens.hash_token(raw_token)).first())
    if game is not None:
        _expire_if_needed(game)
    return game


def _expire_if_needed(game):
    if game.status == GameStatus.WAITING and game.expires_at and game.expires_at <= timezone.now():
        with transaction.atomic():
            locked = Game.objects.select_for_update().get(pk=game.pk)
            if locked.status == GameStatus.WAITING:
                locked.status = GameStatus.EXPIRED
                locked.save(update_fields=["status"])
                GameEvent.objects.create(game=locked, type=GameEvent.Type.EXPIRED)
        game.refresh_from_db()


def join_game(game_id, player):
    """Seat `player` in the free seat. Idempotent: joining twice returns the same seat.
    Returns (game, color, started_now)."""
    with transaction.atomic():
        game = Game.objects.select_for_update().get(pk=game_id)
        seat = game.color_of(player)
        if seat is not None:
            return game, seat, False
        if game.status == GameStatus.WAITING and game.expires_at and game.expires_at <= timezone.now():
            game.status = GameStatus.EXPIRED
            game.save(update_fields=["status"])
            GameEvent.objects.create(game=game, type=GameEvent.Type.EXPIRED)
            raise GameError("expired", _("This invitation has expired."))
        if game.status != GameStatus.WAITING:
            raise GameError("unavailable", _("This game is not open for new players."))
        if game.white_id is None:
            game.white, seat = player, Color.WHITE
        elif game.black_id is None:
            game.black, seat = player, Color.BLACK
        else:  # should not happen while WAITING, but never take an occupied seat
            raise GameError("full", _("Both seats are already taken."))

        now = timezone.now()
        game.status = GameStatus.ACTIVE
        game.started_at = now
        game.clock_updated_at = now
        game.save(update_fields=["white", "black", "status", "started_at", "clock_updated_at"])
        GameEvent.objects.create(game=game, type=GameEvent.Type.JOINED, actor=player, data={"color": seat})
        GameEvent.objects.create(game=game, type=GameEvent.Type.STARTED)
    return game, seat, True


def cancel_game(game_id, player):
    with transaction.atomic():
        game = Game.objects.select_for_update().get(pk=game_id)
        if game.creator_id != player.id:
            raise GameError("forbidden", _("Only the creator can cancel this room."))
        if game.status == GameStatus.CANCELLED:
            return game
        if game.status != GameStatus.WAITING:
            raise GameError("not_waiting", _("Only a waiting room can be cancelled."))
        game.status = GameStatus.CANCELLED
        game.save(update_fields=["status"])
        GameEvent.objects.create(game=game, type=GameEvent.Type.CANCELLED, actor=player)
    return game


# ---------------------------------------------------------------- play

def _board_for(game):
    ucis = list(game.moves.order_by("ply").values_list("uci", flat=True))
    return rules.build_board(game.initial_fen, ucis)


# ---------------------------------------------------------------- clocks
#
# The server keeps each side's remaining time in white_time_ms / black_time_ms and the
# moment they were last brought up to date in clock_updated_at. Only the side to move
# loses time. A side's clock starts after that side has made its first move: White's
# first move and Black's reply are untimed, as on most chess sites, so nobody loses on
# time while the opponent is still opening the link. Increment (Fischer) is added to
# the mover after every move.

def is_timed(game):
    return game.base_seconds is not None and game.white_time_ms is not None


def clock_running(game):
    """The colour whose clock is ticking now, or None."""
    if not is_timed(game) or game.status != GameStatus.ACTIVE or game.ply < 2:
        return None
    return game.turn


def remaining_ms(game, now=None):
    """(white_ms, black_ms) as of `now`, with the running clock's elapsed time taken off."""
    white, black = game.white_time_ms, game.black_time_ms
    running = clock_running(game)
    if running and game.clock_updated_at:
        elapsed = int(((now or timezone.now()) - game.clock_updated_at).total_seconds() * 1000)
        if running == Color.WHITE:
            white -= max(0, elapsed)
        else:
            black -= max(0, elapsed)
    return white, black


def _charge_clock(game, now):
    """Take the running side's elapsed time off its clock and restart the timer at `now`."""
    if not is_timed(game):
        return
    game.white_time_ms, game.black_time_ms = remaining_ms(game, now)
    game.clock_updated_at = now


def _timeout_outcome(game, board, flagged):
    """Loss on time, or a draw if the other side could never mate (FIDE 6.9)."""
    other = chess.BLACK if flagged == Color.WHITE else chess.WHITE
    if not rules.can_any_sequence_mate(board, other):
        return rules.Outcome("1/2-1/2", Termination.TIMEOUT_VS_INSUFFICIENT)
    return rules.Outcome("0-1" if flagged == Color.WHITE else "1-0", Termination.TIMEOUT)


def _flag_if_out_of_time(game, now):
    """End a locked, active game if the side to move has run out of time. Returns True
    if the game ended."""
    running = clock_running(game)
    if running is None:
        return False
    white, black = remaining_ms(game, now)
    if (white if running == Color.WHITE else black) > 0:
        return False
    _charge_clock(game, now)
    if running == Color.WHITE:
        game.white_time_ms = 0
    else:
        game.black_time_ms = 0
    game.save(update_fields=["white_time_ms", "black_time_ms", "clock_updated_at"])
    _finish(game, _timeout_outcome(game, _board_for(game), running))
    return True


def _stop_clock(game, now):
    """Save the clocks as they stand at `now`, just before the game ends."""
    if is_timed(game):
        _charge_clock(game, now)
        game.save(update_fields=["white_time_ms", "black_time_ms", "clock_updated_at"])


def check_flag(game_id):
    """Called when a clock should have run out (by the server's own timer or a client).
    Returns the game if this call ended it on time, otherwise None."""
    with transaction.atomic():
        game = Game.objects.select_for_update().get(pk=game_id)
        if game.status != GameStatus.ACTIVE:
            return None
        return game if _flag_if_out_of_time(game, timezone.now()) else None


def _finish(game, outcome, actor=None):
    game.status = GameStatus.COMPLETED
    game.result = outcome.result
    game.termination = outcome.termination
    game.completed_at = timezone.now()
    if outcome.result == "1-0":
        game.winner_id = game.white_id
    elif outcome.result == "0-1":
        game.winner_id = game.black_id
    game.save(update_fields=["status", "result", "termination", "completed_at", "winner"])
    GameEvent.objects.create(game=game, type=GameEvent.Type.GAME_OVER, actor=actor,
                             data={"result": outcome.result, "termination": outcome.termination})


def make_move(game_id, player, uci, expected_ply, request_id=""):
    """Validate and commit one move. The player's colour comes from the seat they
    hold, never from the client. `expected_ply` must equal the current position
    version, otherwise the move was made against a stale board and is rejected.
    A repeated `request_id` returns the already-committed move (idempotent retry)."""
    request_id = (request_id or "")[:64]
    with transaction.atomic():
        game = Game.objects.select_for_update().get(pk=game_id)
        color = game.color_of(player)
        if color is None:
            raise GameError("not_a_player", _("You are not playing in this game."))

        if request_id:
            existing = game.moves.filter(request_id=request_id).first()
            if existing is not None:
                if existing.player_id != player.id:
                    raise GameError("bad_request", _("Invalid request id."))
                return MoveResult(game, existing, duplicate=True)

        if game.status != GameStatus.ACTIVE:
            raise GameError("not_active", _("This game is not in progress."))
        now = timezone.now()
        if _flag_if_out_of_time(game, now):
            # Not an error: raising here would roll back the result we just saved.
            return MoveResult(game, None, timed_out=True)
        if not isinstance(expected_ply, int) or expected_ply != game.ply:
            raise GameError("stale", _("Your board was out of date. It has been refreshed."))
        if color != game.turn:
            raise GameError("not_your_turn", _("It is not your turn."))

        board = _board_for(game)
        try:
            move = rules.parse_legal_move(board, uci)
        except rules.IllegalMove as exc:
            raise GameError("illegal_move", str(exc)) from None

        san = board.san(move)
        _charge_clock(game, now)
        if is_timed(game) and game.ply >= 2:  # the first move of each side is untimed
            bonus = game.increment_seconds * 1000
            if color == Color.WHITE:
                game.white_time_ms += bonus
            else:
                game.black_time_ms += bonus
        board.push(move)
        game.ply += 1
        game.fen = board.fen()
        try:
            with transaction.atomic():
                record = Move.objects.create(
                    game=game, ply=game.ply, color=color, player=player, uci=move.uci(), san=san,
                    promotion=chess.piece_symbol(move.promotion) if move.promotion else "",
                    fen_after=game.fen, request_id=request_id,
                    white_time_ms=game.white_time_ms, black_time_ms=game.black_time_ms,
                )
        except IntegrityError:
            # Unique (game, ply) guards against any path that skipped the row lock.
            raise GameError("stale", _("Another move was committed first.")) from None
        game.save(update_fields=["ply", "fen", "white_time_ms", "black_time_ms", "clock_updated_at"])

        outcome = rules.automatic_outcome(board)
        if outcome is not None:
            _finish(game, outcome)
    return MoveResult(game, record)


def resign(game_id, player):
    with transaction.atomic():
        game = Game.objects.select_for_update().get(pk=game_id)
        color = game.color_of(player)
        if color is None:
            raise GameError("not_a_player", _("You are not playing in this game."))
        if game.status == GameStatus.COMPLETED and game.termination == Termination.RESIGNATION:
            return game  # duplicate resignation: no change
        if game.status != GameStatus.ACTIVE:
            raise GameError("not_active", _("This game is not in progress."))
        now = timezone.now()
        if _flag_if_out_of_time(game, now):
            return game  # the clock ran out before the resignation arrived
        _stop_clock(game, now)
        result = "0-1" if color == Color.WHITE else "1-0"
        GameEvent.objects.create(game=game, type=GameEvent.Type.RESIGNED, actor=player)
        _finish(game, rules.Outcome(result, Termination.RESIGNATION), actor=player)
    return game


def claim_draw(game_id, player):
    """Threefold repetition or fifty-move claim by the side to move."""
    with transaction.atomic():
        game = Game.objects.select_for_update().get(pk=game_id)
        color = game.color_of(player)
        if color is None:
            raise GameError("not_a_player", _("You are not playing in this game."))
        if game.status != GameStatus.ACTIVE:
            raise GameError("not_active", _("This game is not in progress."))
        if color != game.turn:
            raise GameError("not_your_turn", _("Only the player to move can claim a draw."))
        now = timezone.now()
        if _flag_if_out_of_time(game, now):
            return game  # the clock ran out first; the caller reports the result
        _stop_clock(game, now)
        termination = rules.claimable_draw(_board_for(game))
        if termination is None:
            raise GameError("no_claim", _("There is no valid draw claim in this position."))
        GameEvent.objects.create(game=game, type=GameEvent.Type.DRAW_CLAIMED, actor=player,
                                 data={"termination": termination})
        _finish(game, rules.Outcome("1/2-1/2", termination), actor=player)
    return game


# ---------------------------------------------------------------- serialisation

def _player_info(p):
    if p is None:
        return None
    return {"name": p.display_name, "guest": p.is_guest}


def game_state(game, viewer=None):
    """Full snapshot sent on connect and after reconnects. Contains no secrets."""
    moves = list(game.moves.order_by("ply").values("ply", "uci", "san"))
    board = rules.build_board(game.initial_fen, [m["uci"] for m in moves])
    claim = rules.claimable_draw(board) if game.status == GameStatus.ACTIVE else None
    last = moves[-1]["uci"] if moves else None
    return {
        "game_id": str(game.id),
        "status": game.status,
        "fen": game.fen,
        "ply": game.ply,
        "turn": game.turn,
        "in_check": board.is_check(),
        "last_move": last,
        "moves": moves,
        "white": _player_info(game.white),
        "black": _player_info(game.black),
        "you": game.color_of(viewer),
        "time_control": game.time_control,
        "result": game.result,
        "termination": game.termination,
        "termination_label": game.get_termination_display() if game.termination else "",
        "claimable_draw": claim or "",
        "piece_set": game.piece_set,
        "board_style": game.board_style,
        "clock": _clock_info(game),
    }


def _clock_info(game):
    """Clock snapshot for the client: remaining time as of now and which side is running.
    The client counts the running clock down locally from the moment it receives this."""
    if not is_timed(game):
        return None
    white, black = remaining_ms(game)
    return {"white_ms": max(0, white), "black_ms": max(0, black),
            "running": clock_running(game), "increment_ms": game.increment_seconds * 1000}


def set_style(game_id, player, piece_set=None, board_style=None):
    """Change the board's look. Only the player who created the game may do this."""
    from .models import BoardStyle, PieceSet
    if piece_set is not None and piece_set not in PieceSet.values:
        raise GameError("bad_request", _("Unknown piece set."))
    if board_style is not None and board_style not in BoardStyle.values:
        raise GameError("bad_request", _("Unknown board style."))
    with transaction.atomic():
        game = Game.objects.select_for_update().get(pk=game_id)
        if game.creator_id != player.id:
            raise GameError("not_creator", _("Only the player who created this game can change its look."))
        fields = []
        if piece_set is not None:
            game.piece_set = piece_set
            fields.append("piece_set")
        if board_style is not None:
            game.board_style = board_style
            fields.append("board_style")
        if fields:
            game.save(update_fields=fields)
    return game
