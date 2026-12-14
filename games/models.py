import uuid

import chess
from django.db import models
from django.utils.translation import gettext_lazy as _
from django.db.models import Q

from accounts.models import Player


class GameStatus(models.TextChoices):
    WAITING = "waiting", _("Waiting for opponent")
    ACTIVE = "active", _("In progress")
    COMPLETED = "completed", _("Completed")
    CANCELLED = "cancelled", _("Cancelled")
    EXPIRED = "expired", _("Expired")


class Result(models.TextChoices):
    NONE = "", _("No result")
    WHITE_WINS = "1-0", _("White wins")
    BLACK_WINS = "0-1", _("Black wins")
    DRAW = "1/2-1/2", _("Draw")


class Termination(models.TextChoices):
    NONE = "", _("Not finished")
    CHECKMATE = "checkmate", _("Checkmate")
    STALEMATE = "stalemate", _("Stalemate")
    INSUFFICIENT_MATERIAL = "insufficient_material", _("Insufficient material")
    SEVENTYFIVE_MOVES = "seventyfive_moves", _("Seventy-five-move rule")
    FIVEFOLD_REPETITION = "fivefold_repetition", _("Fivefold repetition")
    THREEFOLD_CLAIM = "threefold_claim", _("Threefold repetition (claimed)")
    FIFTY_MOVES_CLAIM = "fifty_moves_claim", _("Fifty-move rule (claimed)")
    AGREEMENT = "agreement", _("Draw by agreement")
    RESIGNATION = "resignation", _("Resignation")
    TIMEOUT = "timeout", _("Loss on time")
    TIMEOUT_VS_INSUFFICIENT = "timeout_vs_insufficient", _("Time out, opponent cannot mate")


class Color(models.TextChoices):
    WHITE = "white", _("White")
    BLACK = "black", _("Black")


class PieceSet(models.TextChoices):
    BASIC = "basic", _("Black & white")
    WOOD = "wood", _("Wood")
    GLASS = "glass", _("Glass")
    MARBLE = "marble", _("Marble")
    METAL = "metal", _("Metal")


class BoardStyle(models.TextChoices):
    CLASSIC = "classic", _("Classic oak")
    ROSEWOOD = "rosewood", _("Rosewood")
    GLASS = "glass", _("Glass")
    MARBLE = "marble", _("Marble")


class Game(models.Model):
    """One chess match and its invitation room.

    `id` is the internal id used by the WebSocket URL and APIs (always together with a
    seat check). The invitation secret is never stored: only its SHA-256 hash.
    `ply` is the position version: it increases by one with every committed move.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invite_token_hash = models.CharField(max_length=64, unique=True)

    creator = models.ForeignKey(Player, on_delete=models.PROTECT, related_name="created_games")
    white = models.ForeignKey(
        Player, null=True, blank=True, on_delete=models.PROTECT, related_name="games_as_white"
    )
    black = models.ForeignKey(
        Player, null=True, blank=True, on_delete=models.PROTECT, related_name="games_as_black"
    )

    status = models.CharField(max_length=12, choices=GameStatus.choices, default=GameStatus.WAITING)
    is_private = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, help_text="Invitation expiry while waiting")

    time_control = models.CharField(max_length=16, default="unlimited")
    base_seconds = models.PositiveIntegerField(null=True, blank=True, help_text="Empty = unlimited")
    increment_seconds = models.PositiveIntegerField(default=0)

    # Look of the 3D board, chosen by the creator and shown to both players.
    piece_set = models.CharField(max_length=12, choices=PieceSet.choices, default=PieceSet.WOOD)
    board_style = models.CharField(max_length=12, choices=BoardStyle.choices, default=BoardStyle.CLASSIC)

    initial_fen = models.CharField(max_length=100, default=chess.STARTING_FEN)
    fen = models.CharField(max_length=100, default=chess.STARTING_FEN)
    ply = models.PositiveIntegerField(default=0)

    # Clock state (server-authoritative; enforced from Phase 5).
    white_time_ms = models.BigIntegerField(null=True, blank=True)
    black_time_ms = models.BigIntegerField(null=True, blank=True)
    clock_updated_at = models.DateTimeField(null=True, blank=True)

    result = models.CharField(max_length=8, choices=Result.choices, blank=True, default="")
    termination = models.CharField(max_length=32, choices=Termination.choices, blank=True, default="")
    winner = models.ForeignKey(
        Player, null=True, blank=True, on_delete=models.PROTECT, related_name="games_won"
    )

    class Meta:
        indexes = [
            models.Index(fields=["status", "expires_at"]),
            models.Index(fields=["white", "-completed_at"]),
            models.Index(fields=["black", "-completed_at"]),
            models.Index(fields=["-completed_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(white__isnull=True) | Q(black__isnull=True) | ~Q(white=models.F("black")),
                name="game_distinct_players",
            ),
            models.CheckConstraint(
                condition=~Q(status=GameStatus.COMPLETED) | ~Q(result=""),
                name="game_completed_has_result",
            ),
            models.CheckConstraint(
                condition=Q(status=GameStatus.COMPLETED) | Q(result=""),
                name="game_result_only_when_completed",
            ),
            models.CheckConstraint(
                condition=~Q(status=GameStatus.ACTIVE) | (Q(white__isnull=False) & Q(black__isnull=False)),
                name="game_active_has_both_players",
            ),
        ]

    def __str__(self):
        return f"{self.white or '?'} vs {self.black or '?'} ({self.get_status_display()})"

    @property
    def turn(self):
        return Color.WHITE if chess.Board(self.fen).turn == chess.WHITE else Color.BLACK

    def color_of(self, player):
        if player is None:
            return None
        if self.white_id == player.id:
            return Color.WHITE
        if self.black_id == player.id:
            return Color.BLACK
        return None


class Move(models.Model):
    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="moves")
    ply = models.PositiveIntegerField(help_text="1 = White's first move")
    color = models.CharField(max_length=5, choices=Color.choices)
    player = models.ForeignKey(Player, on_delete=models.PROTECT, related_name="moves")
    uci = models.CharField(max_length=5)
    san = models.CharField(max_length=10)
    promotion = models.CharField(max_length=1, blank=True, default="")
    fen_after = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    white_time_ms = models.BigIntegerField(null=True, blank=True)
    black_time_ms = models.BigIntegerField(null=True, blank=True)
    request_id = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["game", "ply"]
        constraints = [
            models.UniqueConstraint(fields=["game", "ply"], name="move_unique_ply"),
            models.UniqueConstraint(
                fields=["game", "request_id"],
                condition=~Q(request_id=""),
                name="move_unique_request_id",
            ),
            models.CheckConstraint(condition=Q(ply__gte=1), name="move_ply_positive"),
        ]

    def __str__(self):
        return f"{self.ply}. {self.san}"


class GameEvent(models.Model):
    class Type(models.TextChoices):
        CREATED = "created"
        JOINED = "joined"
        STARTED = "started"
        CANCELLED = "cancelled"
        EXPIRED = "expired"
        RESIGNED = "resigned"
        DRAW_OFFERED = "draw_offered"
        DRAW_OFFER_WITHDRAWN = "draw_offer_withdrawn"
        DRAW_ACCEPTED = "draw_accepted"
        DRAW_DECLINED = "draw_declined"
        DRAW_CLAIMED = "draw_claimed"
        GAME_OVER = "game_over"

    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="events")
    type = models.CharField(max_length=32, choices=Type.choices)
    actor = models.ForeignKey(Player, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    data = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["game", "created_at"])]


class DrawOffer(models.Model):
    """Draw offers (workflow implemented in Phase 5)."""

    class Status(models.TextChoices):
        PENDING = "pending"
        ACCEPTED = "accepted"
        DECLINED = "declined"
        WITHDRAWN = "withdrawn"
        LAPSED = "lapsed"  # opponent moved instead of answering

    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="draw_offers")
    offered_by = models.ForeignKey(Player, on_delete=models.PROTECT, related_name="draw_offers")
    ply = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["game"], condition=Q(status="pending"), name="one_pending_draw_offer_per_game"
            )
        ]
