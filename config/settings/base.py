"""Settings shared by every environment.

Values that differ between machines (secrets, database URL, Redis URL, hosts)
come from environment variables. See `.env.example`.
"""
import os
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env")


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
DEBUG = False
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "daphne",  # must come before staticfiles so `runserver` serves ASGI
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "channels",
    "accounts",
    "games",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "accounts.context_processors.current_player",
                "games.context_processors.ads",
                "games.context_processors.languages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Database: DATABASE_URL, e.g. postgres://chess:secret@localhost:5432/chess
# Hosted PostgreSQL (Neon, Supabase, ...) gives a URL ending in ?sslmode=require; paste it as is.
# Falls back to SQLite for a quick first run.
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=int(os.environ.get("DATABASE_CONN_MAX_AGE", "0")),
        conn_health_checks=True,
    )
}
_db = DATABASES["default"]
if _db["ENGINE"] == "django.db.backends.postgresql":
    _db.setdefault("OPTIONS", {})
    # DATABASE_SSL_REQUIRE=1 forces TLS even if the URL forgot ?sslmode=require.
    if os.environ.get("DATABASE_SSL_REQUIRE", "0") == "1":
        _db["OPTIONS"].setdefault("sslmode", "require")
    # Give up quickly on an unreachable server instead of hanging a request.
    _db["OPTIONS"].setdefault("connect_timeout", int(os.environ.get("DATABASE_CONNECT_TIMEOUT", "10")))
    # Transaction-mode poolers (PgBouncer: Neon "-pooler" hosts, Supabase port 6543) cannot keep
    # server-side cursors open between transactions, and close server connections themselves.
    _pooled = os.environ.get("DATABASE_POOLER")
    if _pooled is None:
        _pooled = "1" if ("-pooler." in str(_db.get("HOST", "")) or str(_db.get("PORT", "")) == "6543") else "0"
    if _pooled == "1":
        _db["DISABLE_SERVER_SIDE_CURSORS"] = True
        _db["CONN_MAX_AGE"] = 0

# Redis: REDIS_URL, e.g. redis://localhost:6379/0, or a hosted one such as
# redis://default:PASSWORD@redis-12345.c1.asia-south1-1.gce.cloud.redislabs.com:12345 (Redis Cloud)
# or rediss://default:PASSWORD@name.upstash.io:6379 (rediss = TLS).
# REDIS_KEY_PREFIX keeps two copies of the site apart when they share one Redis database
# (e.g. your PC and the public server): without it their game groups would mix.
REDIS_URL = os.environ.get("REDIS_URL", "")
REDIS_KEY_PREFIX = os.environ.get("REDIS_KEY_PREFIX", "")

# Channels: Redis when REDIS_URL is set, in-memory otherwise (single process only).
if REDIS_URL:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            # channels-redis waits up to 5 s for new messages (BZPOPMIN). redis-py 8 gives
            # up reading after 5 s by default, which killed every idle WebSocket every
            # 5 s. Read timeout must be longer than that wait. health_check_interval pings
            # connections a hosted Redis may have dropped while idle.
            "CONFIG": {
                "hosts": [{"address": REDIS_URL, "socket_timeout": 15,
                           "socket_connect_timeout": 5, "health_check_interval": 30}],
                "prefix": f"{REDIS_KEY_PREFIX}asgi",
            },
        }
    }
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

# Used by the simple rate limiter. Use Redis in production so limits are shared
# across workers.
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": REDIS_KEY_PREFIX,
            "OPTIONS": {"socket_timeout": 5, "socket_connect_timeout": 5, "health_check_interval": 30},
        }
    }
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en"
# English and Bangla. The visitor's choice is kept in the django_language cookie
# (set by the language button in the header, via django.views.i18n.set_language).
LANGUAGES = [
    ("en", "English"),
    ("bn", "বাংলা"),
    ("fr", "Français"),
    ("zh-hans", "简体中文"),
    ("es", "Español"),
    ("ja", "日本語"),
    ("ko", "한국어"),
    ("hi", "हिन्दी"),
    ("ta", "தமிழ்"),
    ("ml", "മലയാളം"),
    ("si", "සිංහල"),
    ("my", "မြန်မာ"),
]
# Flag shown beside each language in the menu: a country where the language is spoken
# (static/vendor/flag-icons/<code>.svg).
LANGUAGE_FLAGS = {
    "en": "gb", "bn": "bd", "fr": "fr", "zh-hans": "cn", "es": "es", "ja": "jp",
    "ko": "kr", "hi": "in", "ta": "in", "ml": "in", "si": "lk", "my": "mm",
}
LOCALE_PATHS = [BASE_DIR / "locale"]
LANGUAGE_COOKIE_AGE = 60 * 60 * 24 * 365
LANGUAGE_COOKIE_SAMESITE = "Lax"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "config.staticversion.VersionedStaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "home"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 60  # guest identities last 60 days

# Google AdSense. Leave ADSENSE_CLIENT_ID empty to show no ads at all.
ADSENSE_CLIENT_ID = os.environ.get("ADSENSE_CLIENT_ID", "")  # e.g. ca-pub-1234567890123456
ADSENSE_SLOTS = {
    "home": os.environ.get("ADSENSE_SLOT_HOME", ""),
    "game": os.environ.get("ADSENSE_SLOT_GAME", ""),
    "page": os.environ.get("ADSENSE_SLOT_PAGE", ""),
}
# Draw dashed boxes where ads will go (handy while designing; off in production).
SHOW_AD_PLACEHOLDERS = os.environ.get("SHOW_AD_PLACEHOLDERS", "0") == "1"

# Game settings
CHESS_INVITE_TTL_HOURS = int(os.environ.get("CHESS_INVITE_TTL_HOURS", "24"))
CHESS_WS_MAX_MESSAGE_BYTES = 2048
CHESS_WS_MAX_VOICE_BYTES = 16384  # voice call set-up messages are bigger
CHESS_RATE_LIMITS = {
    # name: (max requests, window seconds)
    "create_game": (10, 60),
    "join_game": (20, 60),
}

# Voice chat (see games/voice.py)
VOICE_STUN_URLS = env_list("VOICE_STUN_URLS", "stun:stun.l.google.com:19302,stun:stun.cloudflare.com:3478")
TURN_URLS = env_list("TURN_URLS")
TURN_USERNAME = os.environ.get("TURN_USERNAME", "")
TURN_CREDENTIAL = os.environ.get("TURN_CREDENTIAL", "")
CLOUDFLARE_TURN_KEY_ID = os.environ.get("CLOUDFLARE_TURN_KEY_ID", "")
CLOUDFLARE_TURN_API_TOKEN = os.environ.get("CLOUDFLARE_TURN_API_TOKEN", "")
# Set by `manage.py runserver_lan`: where the https copy of the site listens.
LOCAL_HTTPS_PORT = None

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"redact_tokens": {"()": "config.logfilters.RedactInviteTokens"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "filters": ["redact_tokens"]}},
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
    "loggers": {
        # Dev-server access log: replace its own handler so tokens get redacted too.
        "django.channels.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
        # Replaces Django's default "django" handler (which would bypass the filter).
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
