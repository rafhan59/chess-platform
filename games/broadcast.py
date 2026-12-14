"""Send game events to everyone connected to a game's Channels group.

Works from sync code (views, services) and goes through the channel layer, so with
Redis every worker process serving the room receives the event.
"""
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction


def group_name(game_id):
    return f"game_{game_id}"


async def send_async(game_id, event, payload):
    layer = get_channel_layer()
    await layer.group_send(group_name(game_id), {"type": "game.event", "event": event, "payload": payload})


def send_on_commit(game_id, event, payload):
    """Broadcast only once the surrounding transaction has committed."""
    def _send():
        async_to_sync(send_async)(game_id, event, payload)
    transaction.on_commit(_send)
