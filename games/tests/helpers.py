from accounts.models import Player
from games import services


def make_players(n=2):
    return [Player.objects.create(display_name=f"P{i}") for i in range(n)]


def active_game(white=None, black=None, time_control="unlimited"):
    """Create a game with `white` as creator and `black` joined."""
    if white is None or black is None:
        white, black = make_players()
    game, token = services.create_game(white, time_control, "white")
    game, _, _ = services.join_game(game.id, black)
    return game, token, white, black


def play(game, white, black, sans_or_ucis):
    """Play a list of UCI moves alternating sides, starting from the current ply."""
    game.refresh_from_db()
    for uci in sans_or_ucis:
        mover = white if game.turn == "white" else black
        result = services.make_move(game.id, mover, uci, game.ply)
        game = result.game
    game.refresh_from_db()
    return game
