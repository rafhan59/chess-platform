import uuid

from django.conf import settings
from django.db import models


class Player(models.Model):
    """A person who can sit at a chessboard.

    Created when a visitor gives their name to create or join a game. The Player id is
    kept in the server-side Django session, so the browser only holds the session cookie.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Unused since sign-in was removed; kept so older players' account links are not lost.
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,  # keep shared game records if an account is deleted
        related_name="player",
    )
    display_name = models.CharField(max_length=40)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["created_at"])]

    def __str__(self):
        return self.display_name
