"""Small fixed-window rate limiter backed by Django's cache (Redis in production)."""
from django.conf import settings
from django.core.cache import cache


def hit(name, key):
    """Count one request. Return True if it is allowed, False if over the limit."""
    limit, window = settings.CHESS_RATE_LIMITS[name]
    cache_key = f"rl:{name}:{key}"
    if cache.add(cache_key, 1, timeout=window):
        return True
    try:
        count = cache.incr(cache_key)
    except ValueError:  # expired between add() and incr()
        cache.set(cache_key, 1, timeout=window)
        return True
    return count <= limit


def client_key(request, player=None):
    if player is not None:
        return f"p:{player.id}"
    return f"ip:{request.META.get('REMOTE_ADDR', '')}"
