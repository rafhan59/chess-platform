"""ICE servers for the players' voice call.

The call is WebRTC: sound goes straight from one browser to the other and never touches
this server, which only passes the set-up messages along (see games.consumers). To find a
path between them, browsers need:

* STUN: tells a browser its own public address. Free public servers do this.
* TURN: a relay for the pairs of networks that refuse any direct connection (many mobile
  networks and offices). Set up one of these in .env:
    - CLOUDFLARE_TURN_KEY_ID + CLOUDFLARE_TURN_API_TOKEN: short-lived passwords are made
      here for each call, so the token never reaches a browser.
    - TURN_URLS + TURN_USERNAME + TURN_CREDENTIAL: any other TURN server.
"""
import json
import logging
import urllib.request

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

CLOUDFLARE_URL = "https://rtc.live.cloudflare.com/v1/turn/keys/{key}/credentials/generate-ice-servers"
CREDENTIAL_TTL = 24 * 60 * 60  # how long a relay password works, seconds
CACHE_KEY = "voice:cloudflare-ice"
CACHE_SECONDS = 60 * 60  # so every handed-out password has at least 23 hours left
FAILURE_CACHE_SECONDS = 30  # do not make every player wait while Cloudflare is down


def ice_servers():
    """The list a browser passes to RTCPeerConnection. Blocking: may call Cloudflare."""
    servers = []
    if settings.VOICE_STUN_URLS:
        servers.append({"urls": settings.VOICE_STUN_URLS})
    if settings.TURN_URLS:
        servers.append({"urls": settings.TURN_URLS, "username": settings.TURN_USERNAME,
                        "credential": settings.TURN_CREDENTIAL})
    return servers + _cloudflare_servers()


def _cloudflare_servers():
    if not (settings.CLOUDFLARE_TURN_KEY_ID and settings.CLOUDFLARE_TURN_API_TOKEN):
        return []
    servers = cache.get(CACHE_KEY)
    if servers is not None:
        return servers
    try:
        servers, keep = _fetch_cloudflare(), CACHE_SECONDS
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # Most calls still connect directly, so carry on without the relay.
        logger.warning("Cloudflare TURN credentials unavailable: %s", exc)
        servers, keep = [], FAILURE_CACHE_SECONDS
    cache.set(CACHE_KEY, servers, timeout=keep)
    return servers


def _fetch_cloudflare():
    request = urllib.request.Request(
        CLOUDFLARE_URL.format(key=settings.CLOUDFLARE_TURN_KEY_ID),
        data=json.dumps({"ttl": CREDENTIAL_TTL}).encode(),
        headers={"Authorization": f"Bearer {settings.CLOUDFLARE_TURN_API_TOKEN}",
                 "Content-Type": "application/json", "User-Agent": "chess-site"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        servers = json.load(response)["iceServers"]
    return servers if isinstance(servers, list) else [servers]
