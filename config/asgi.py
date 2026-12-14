"""ASGI entry point: HTTP goes to Django, WebSockets go to Channels consumers.

WebSockets are wrapped in:
* AllowedHostsOriginValidator: rejects connections whose Origin is not in ALLOWED_HOSTS
  (stops other websites from opening a socket with a visitor's cookies).
* AuthMiddlewareStack: loads the Django session and user from the session cookie.
"""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
django_asgi_app = get_asgi_application()

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402

from games.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": AllowedHostsOriginValidator(AuthMiddlewareStack(URLRouter(websocket_urlpatterns))),
})
