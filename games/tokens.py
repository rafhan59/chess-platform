import hashlib
import secrets

TOKEN_BYTES = 24  # 192 bits of randomness, URL-safe base64 -> 32 characters


def new_token():
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def looks_like_token(raw):
    return isinstance(raw, str) and 16 <= len(raw) <= 64
