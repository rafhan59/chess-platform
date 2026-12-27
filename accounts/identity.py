"""Resolve the Player behind an HTTP request or a WebSocket scope.

There is no sign-in: a visitor becomes a Player by giving a name when creating or
joining a game. The player id is never taken from client input. It comes from the
Django session (server-side storage keyed by a signed, HttpOnly cookie).
"""
from .models import Player

SESSION_KEY = "player_id"


def _session_player(session):
    player_id = session.get(SESSION_KEY)
    if not player_id:
        return None
    return Player.objects.filter(id=player_id).first()


def get_player(request):
    """This browser's Player, or None if it has not created or joined a game yet."""
    return _session_player(request.session)


def get_or_create_player(request, name):
    """This browser's Player, now called `name`."""
    player = _session_player(request.session)
    if player is None:
        player = Player.objects.create(display_name=name)
        request.session[SESSION_KEY] = str(player.id)
    elif player.display_name != name:
        player.display_name = name
        player.save(update_fields=["display_name"])
    return player


def player_from_scope(scope):
    """Synchronous helper for WebSocket consumers (wrap with database_sync_to_async)."""
    session = scope.get("session")
    return None if session is None else _session_player(session)
