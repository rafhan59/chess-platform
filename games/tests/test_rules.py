"""Chess rules through the service layer: python-chess decides, we check that the
decisions reach the database correctly (automatic vs. claimed draws especially)."""
import chess
from django.test import TestCase

from games import rules, services
from games.models import Game, GameStatus, Termination

from .helpers import active_game, play

FOOLS_MATE = ["f2f3", "e7e5", "g2g4", "d8h4"]


def game_from_fen(fen):
    game, token, white, black = active_game()
    game.initial_fen = game.fen = fen
    game.save()
    return game, white, black


class LegalityTests(TestCase):
    def test_normal_move_and_san(self):
        game, _, w, b = active_game()
        r = services.make_move(game.id, w, "e2e4", 0)
        self.assertEqual(r.move.san, "e4")
        self.assertEqual(r.game.ply, 1)

    def test_illegal_move_rejected(self):
        game, _, w, b = active_game()
        with self.assertRaises(services.GameError) as ctx:
            services.make_move(game.id, w, "e2e5", 0)
        self.assertEqual(ctx.exception.code, "illegal_move")

    def test_malformed_move_rejected(self):
        game, _, w, b = active_game()
        for bad in ["", "zz", "e2", "e2e4qq", "a9a1"]:
            with self.assertRaises(services.GameError):
                services.make_move(game.id, w, bad, 0)

    def test_cannot_move_into_check(self):
        # White king e1, black rook e8 controls the e-file... king may not go to e2.
        game, w, b = game_from_fen("4r1k1/8/8/8/8/8/8/3K4 w - - 0 1")
        with self.assertRaises(services.GameError):
            services.make_move(game.id, w, "d1e2", 0)
        services.make_move(game.id, w, "d1c2", 0)

    def test_pinned_piece_cannot_move(self):
        game, w, b = game_from_fen("4r1k1/8/8/8/8/8/4N3/4K3 w - - 0 1")
        with self.assertRaises(services.GameError):
            services.make_move(game.id, w, "e2c3", 0)


class SpecialMoveTests(TestCase):
    def test_kingside_and_queenside_castling(self):
        game, w, b = game_from_fen("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        r = services.make_move(game.id, w, "e1g1", 0)
        self.assertEqual(r.move.san, "O-O")
        r = services.make_move(game.id, b, "e8c8", 1)
        self.assertEqual(r.move.san, "O-O-O")

    def test_castling_through_attacked_square_forbidden(self):
        # Black rook on f8 attacks f1: white may not castle kingside.
        game, w, b = game_from_fen("4kr2/8/8/8/8/8/8/R3K2R w KQ - 0 1")
        with self.assertRaises(services.GameError):
            services.make_move(game.id, w, "e1g1", 0)
        services.make_move(game.id, w, "e1c1", 0)

    def test_castling_out_of_check_forbidden(self):
        game, w, b = game_from_fen("4r1k1/8/8/8/8/8/8/R3K2R w KQ - 0 1")
        with self.assertRaises(services.GameError):
            services.make_move(game.id, w, "e1g1", 0)

    def test_castling_after_rook_moved_forbidden(self):
        game, w, b = game_from_fen("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        game = play(game, w, b, ["h1h2", "a8a7", "h2h1", "a7a8"])
        with self.assertRaises(services.GameError):
            services.make_move(game.id, w, "e1g1", game.ply)

    def test_en_passant_and_its_expiry(self):
        game, _, w, b = active_game()
        game = play(game, w, b, ["e2e4", "a7a6", "e4e5", "d7d5"])
        r = services.make_move(game.id, w, "e5d6", game.ply)
        self.assertEqual(r.move.san, "exd6")
        # Expiry: if white waits one move, en passant is gone.
        game2, _, w2, b2 = active_game()
        game2 = play(game2, w2, b2, ["e2e4", "a7a6", "e4e5", "d7d5", "h2h3", "a6a5"])
        with self.assertRaises(services.GameError):
            services.make_move(game2.id, w2, "e5d6", game2.ply)

    def test_en_passant_illegal_when_it_exposes_king(self):
        # Capturing en passant would remove both pawns from rank 5 and expose the king.
        game, w, b = game_from_fen("8/2p5/8/KP5r/8/8/8/7k b - - 0 1")
        game = play(game, w, b, ["c7c5"])
        with self.assertRaises(services.GameError):
            services.make_move(game.id, w, "b5c6", game.ply)

    def test_all_four_promotions_including_capture(self):
        for piece, san in [("q", "bxa8=Q+"), ("r", "bxa8=R+"), ("b", "bxa8=B"), ("n", "bxa8=N")]:
            game, w, b = game_from_fen("r3k3/1P6/8/8/8/8/8/4K3 w - - 0 1")
            r = services.make_move(game.id, w, "b7a8" + piece, 0)
            self.assertEqual(r.move.san, san)
            self.assertEqual(r.move.promotion, piece)

    def test_promotion_without_piece_is_illegal(self):
        game, w, b = game_from_fen("4k3/1P6/8/8/8/8/8/4K3 w - - 0 1")
        with self.assertRaises(services.GameError):
            services.make_move(game.id, w, "b7b8", 0)


class EndingTests(TestCase):
    def test_checkmate(self):
        game, _, w, b = active_game()
        game = play(game, w, b, FOOLS_MATE)
        self.assertEqual(game.status, GameStatus.COMPLETED)
        self.assertEqual(game.result, "0-1")
        self.assertEqual(game.termination, Termination.CHECKMATE)
        self.assertEqual(game.winner, b)

    def test_no_moves_after_game_over(self):
        game, _, w, b = active_game()
        game = play(game, w, b, FOOLS_MATE)
        with self.assertRaises(services.GameError) as ctx:
            services.make_move(game.id, w, "a2a3", game.ply)
        self.assertEqual(ctx.exception.code, "not_active")

    def test_stalemate(self):
        game, w, b = game_from_fen("7k/5Q2/6K1/8/8/8/8/8 w - - 0 1")
        game = play(game, w, b, ["f7f6"])  # not stalemate yet
        self.assertEqual(game.status, GameStatus.ACTIVE)
        game, w, b = game_from_fen("7k/8/6K1/8/8/8/8/5Q2 w - - 0 1")
        game = play(game, w, b, ["f1f7"])
        self.assertEqual(game.termination, Termination.STALEMATE)
        self.assertEqual(game.result, "1/2-1/2")

    def test_insufficient_material(self):
        game, w, b = game_from_fen("4k3/8/8/8/8/8/3n4/4K3 w - - 0 1")
        game = play(game, w, b, ["e1d2"])
        self.assertEqual(game.termination, Termination.INSUFFICIENT_MATERIAL)

    def test_seventyfive_move_rule_is_automatic(self):
        game, w, b = game_from_fen("4k3/8/8/8/8/8/8/R3K3 w - - 149 100")
        game = play(game, w, b, ["a1a2"])
        self.assertEqual(game.termination, Termination.SEVENTYFIVE_MOVES)

    def test_fifty_move_rule_needs_a_claim(self):
        game, w, b = game_from_fen("4k3/8/8/8/8/8/8/R3K3 w - - 99 100")
        game = play(game, w, b, ["a1a2"])
        self.assertEqual(game.status, GameStatus.ACTIVE)  # not automatic
        with self.assertRaises(services.GameError):  # white is not to move
            services.claim_draw(game.id, w)
        game = services.claim_draw(game.id, b)
        self.assertEqual(game.termination, Termination.FIFTY_MOVES_CLAIM)
        self.assertEqual(game.result, "1/2-1/2")

    def test_threefold_needs_a_claim_and_fivefold_is_automatic(self):
        game, _, w, b = active_game()
        shuffle = ["g1f3", "g8f6", "f3g1", "f6g8"]
        game = play(game, w, b, shuffle * 2)  # start position now seen 3 times
        self.assertEqual(game.status, GameStatus.ACTIVE)
        self.assertEqual(services.game_state(game)["claimable_draw"], Termination.THREEFOLD_CLAIM)
        game = play(game, w, b, shuffle * 2)  # fifth occurrence
        self.assertEqual(game.status, GameStatus.COMPLETED)
        self.assertEqual(game.termination, Termination.FIVEFOLD_REPETITION)

    def test_threefold_claim_succeeds(self):
        game, _, w, b = active_game()
        game = play(game, w, b, ["g1f3", "g8f6", "f3g1", "f6g8"] * 2)
        game = services.claim_draw(game.id, w)
        self.assertEqual(game.termination, Termination.THREEFOLD_CLAIM)

    def test_claim_rejected_without_repetition(self):
        game, _, w, b = active_game()
        with self.assertRaises(services.GameError) as ctx:
            services.claim_draw(game.id, w)
        self.assertEqual(ctx.exception.code, "no_claim")

    def test_resignation_is_idempotent(self):
        game, _, w, b = active_game()
        game = services.resign(game.id, w)
        self.assertEqual((game.result, game.termination), ("0-1", Termination.RESIGNATION))
        again = services.resign(game.id, w)
        self.assertEqual(again.result, "0-1")
        self.assertEqual(game.events.filter(type="resigned").count(), 1)


class RulesModuleTests(TestCase):
    def test_replay_keeps_repetition_history(self):
        board = rules.build_board(chess.STARTING_FEN, ["g1f3", "g8f6", "f3g1", "f6g8"] * 2)
        self.assertTrue(board.is_repetition(3))


class ClockTests(TestCase):
    def _game(self, tc="3+2"):
        from .helpers import active_game
        return active_game(time_control=tc)

    def _age_clock(self, game, ms):
        from datetime import timedelta
        from django.utils import timezone
        Game.objects.filter(pk=game.pk).update(clock_updated_at=timezone.now() - timedelta(milliseconds=ms))
        game.refresh_from_db()

    def test_first_move_of_each_side_is_untimed(self):
        game, _, w, b = self._game()
        self._age_clock(game, 500_000)  # long wait before White's first move
        game = play(game, w, b, ["e2e4"])
        self._age_clock(game, 500_000)
        game = play(game, w, b, ["e7e5"])
        self.assertEqual((game.white_time_ms, game.black_time_ms), (180_000, 180_000))
        self.assertEqual(services.clock_running(game), "white")

    def test_time_is_charged_and_increment_added(self):
        game, _, w, b = self._game()
        game = play(game, w, b, ["e2e4", "e7e5"])
        self._age_clock(game, 10_000)
        game = play(game, w, b, ["g1f3"])
        # 180 s - 10 s used + 2 s increment
        self.assertAlmostEqual(game.white_time_ms, 172_000, delta=300)
        self.assertEqual(game.black_time_ms, 180_000)
        move = game.moves.order_by("-ply").first()
        self.assertEqual(move.white_time_ms, game.white_time_ms)

    def test_move_after_time_ran_out_loses_on_time(self):
        game, _, w, b = self._game()
        game = play(game, w, b, ["e2e4", "e7e5"])
        self._age_clock(game, 181_000)
        result = services.make_move(game.id, w, "g1f3", game.ply)
        self.assertTrue(result.timed_out)
        game.refresh_from_db()
        self.assertEqual((game.status, game.result, game.termination), ("completed", "0-1", "timeout"))
        self.assertEqual(game.white_time_ms, 0)
        self.assertEqual(game.ply, 2)

    def test_timeout_against_lone_king_is_a_draw(self):
        game, _, w, b = self._game()
        # Black has only a king: White flags, but Black could never mate.
        Game.objects.filter(pk=game.pk).update(initial_fen="4k3/8/8/8/8/8/8/R3K3 w - - 0 1",
                                               fen="4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
        game.refresh_from_db()
        game = play(game, w, b, ["a1a2", "e8d8"])
        self._age_clock(game, 181_000)
        self.assertIsNotNone(services.check_flag(game.id))
        game.refresh_from_db()
        self.assertEqual((game.result, game.termination), ("1/2-1/2", "timeout_vs_insufficient"))

    def test_check_flag_does_nothing_with_time_left_or_no_clock(self):
        game, _, w, b = self._game()
        game = play(game, w, b, ["e2e4", "e7e5"])
        self.assertIsNone(services.check_flag(game.id))
        game2, _, w2, b2 = self._game("unlimited")
        game2 = play(game2, w2, b2, ["e2e4", "e7e5"])
        self._age_clock(game2, 10**9)
        self.assertIsNone(services.check_flag(game2.id))
        self.assertIsNone(services.game_state(game2)["clock"])

    def test_resigning_stops_the_clock(self):
        game, _, w, b = self._game()
        game = play(game, w, b, ["e2e4", "e7e5"])
        self._age_clock(game, 5_000)
        services.resign(game.id, w)
        game.refresh_from_db()
        self.assertAlmostEqual(game.white_time_ms, 175_000, delta=300)
        self.assertEqual(services.game_state(game)["clock"]["running"], None)
