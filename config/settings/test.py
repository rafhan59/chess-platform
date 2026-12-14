from .base import *  # noqa: F401,F403

SECRET_KEY = "test-only-key"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Tests use in-process layers unless TEST_USE_REDIS=1 (integration run against Redis).
import os  # noqa: E402

if os.environ.get("TEST_USE_REDIS") != "1":
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
