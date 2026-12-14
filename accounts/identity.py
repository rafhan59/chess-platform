"""Resolve the Player behind an HTTP request or a WebSocket scope.

The player id is never taken from client input. It comes from the Django session
(server-side storage keyed by a signed, HttpOnly cookie) or from the logged-in user.
"""
import secrets

from django.db import transaction

from .models import Player

SESSION_KEY = "player_id"


def _guest_name():
    return f"Guest-{secrets.token_hex(2).upper()}"


def get_player(request, create=True):
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        player = Player.objects.filter(user=user).first()
        if player is None:
            guest = _session_player(request.session)
            if guest is not None and guest.user_id is None:
                player = attach_guest_to_user(guest, user)
            elif create:
                player = Player.objects.create(user=user, display_name=user.get_username()[:40])
        if player is not None:
            request.session[SESSION_KEY] = str(player.id)
        return player

    player = _session_player(request.session)
    if player is not None and player.user_id is not None:
        # Session points at an account player but the user is logged out: start fresh.
        player = None
    if player is None and create:
        player = Player.objects.create(display_name=_guest_name())
        request.session[SESSION_KEY] = str(player.id)
    return player


def _session_player(session):
    player_id = session.get(SESSION_KEY)
    if not player_id:
        return None
    return Player.objects.filter(id=player_id).first()


@transaction.atomic
def attach_guest_to_user(guest, user):
    guest = Player.objects.select_for_update().get(id=guest.id)
    guest.user = user
    guest.display_name = user.get_username()[:40]
    guest.save(update_fields=["user", "display_name"])
    return guest


def player_from_scope(scope):
    """Synchronous helper for WebSocket consumers (wrap with database_sync_to_async)."""
    user = scope.get("user")
    if user is not None and user.is_authenticated:
        return Player.objects.filter(user=user).first()
    session = scope.get("session")
    if session is None:
        return None
    player = _session_player(session)
    if player is not None and player.user_id is not None:
        return None
    return player
