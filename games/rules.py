"""Thin wrapper around python-chess, the single source of truth for chess rules.

We rebuild the board by replaying moves from the initial position rather than loading
the last FEN, because a FEN does not carry position history, and repetition rules need it.
"""
from dataclasses import dataclass

import chess

from .models import Result, Termination

UCI_MAX_LENGTH = 5


class IllegalMove(Exception):
    pass


@dataclass(frozen=True)
class Outcome:
    result: str
    termination: str


_AUTOMATIC = {
    chess.Termination.CHECKMATE: Termination.CHECKMATE,
    chess.Termination.STALEMATE: Termination.STALEMATE,
    chess.Termination.INSUFFICIENT_MATERIAL: Termination.INSUFFICIENT_MATERIAL,
    chess.Termination.SEVENTYFIVE_MOVES: Termination.SEVENTYFIVE_MOVES,
    chess.Termination.FIVEFOLD_REPETITION: Termination.FIVEFOLD_REPETITION,
}


def build_board(initial_fen, ucis):
    board = chess.Board(initial_fen)
    for uci in ucis:
        board.push(chess.Move.from_uci(uci))
    return board


def parse_legal_move(board, uci):
    """Return a legal chess.Move for `uci` in this position, or raise IllegalMove."""
    if not isinstance(uci, str) or not 4 <= len(uci) <= UCI_MAX_LENGTH:
        raise IllegalMove("Malformed move")
    try:
        move = chess.Move.from_uci(uci.lower())
    except (chess.InvalidMoveError, ValueError):
        raise IllegalMove("Malformed move") from None
    if move not in board.legal_moves:
        raise IllegalMove("Illegal move")
    return move


def result_string(winner_color):
    if winner_color is None:
        return Result.DRAW
    return Result.WHITE_WINS if winner_color == chess.WHITE else Result.BLACK_WINS


def automatic_outcome(board):
    """Endings that apply without anyone asking: checkmate, stalemate, insufficient
    material, the 75-move rule and fivefold repetition. Threefold repetition and the
    50-move rule are NOT included here because FIDE makes them claim-based."""
    outcome = board.outcome(claim_draw=False)
    if outcome is None:
        return None
    return Outcome(result_string(outcome.winner), _AUTOMATIC[outcome.termination])


def claimable_draw(board):
    """A draw the side to move may claim in the current position (FIDE 9.2 / 9.3).

    Only claims about the *current* position are supported; claiming by announcing a
    move that would produce the repetition is not implemented yet.
    """
    if board.is_game_over(claim_draw=False):
        return None
    if board.is_repetition(3):
        return Termination.THREEFOLD_CLAIM
    if board.halfmove_clock >= 100:
        return Termination.FIFTY_MOVES_CLAIM
    return None


def can_any_sequence_mate(board, color):
    """Used for loss-on-time: if the opponent of the flagged player has no way to mate,
    the game is drawn (FIDE 6.9). python-chess's has_insufficient_material is a
    conservative approximation of 'no legal sequence can mate'."""
    return not board.has_insufficient_material(color)
