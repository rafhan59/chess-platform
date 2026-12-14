from django.test import TestCase

from games import services

from .helpers import active_game


class BoardLookTests(TestCase):
    def test_creator_can_change_look_and_state_reports_it(self):
        game, _, white, black = active_game()
        services.set_style(game.id, white, piece_set="glass", board_style="rosewood")
        game.refresh_from_db()
        self.assertEqual((game.piece_set, game.board_style), ("glass", "rosewood"))
        state = services.game_state(game, black)
        self.assertEqual((state["piece_set"], state["board_style"]), ("glass", "rosewood"))

    def test_only_creator_may_change_look(self):
        game, _, white, black = active_game()
        with self.assertRaises(services.GameError) as ctx:
            services.set_style(game.id, black, piece_set="metal")
        self.assertEqual(ctx.exception.code, "not_creator")
        game.refresh_from_db()
        self.assertEqual(game.piece_set, "wood")

    def test_unknown_values_are_rejected(self):
        game, _, white, _ = active_game()
        for kwargs in ({"piece_set": "gold"}, {"board_style": "<script>"}):
            with self.assertRaises(services.GameError):
                services.set_style(game.id, white, **kwargs)
