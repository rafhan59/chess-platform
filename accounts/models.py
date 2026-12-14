import uuid

from django.conf import settings
from django.db import models


class Player(models.Model):
    """A person who can sit at a chessboard.

    Two kinds exist:
    * Guest players: created for an anonymous browser. The Player id is kept in the
      server-side Django session, so the browser only holds the signed session cookie.
    * Account players: linked to a Django user, so history follows them across devices.

    When a guest signs in, their guest Player is attached to the account
    (see `accounts.identity.attach_guest_to_user`).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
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

    @property
    def is_guest(self):
        return self.user_id is None

    def __str__(self):
        return self.display_name
