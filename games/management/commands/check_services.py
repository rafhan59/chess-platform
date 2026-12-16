"""Check that the database and Redis in .env are reachable and ready.

    python manage.py check_services

Prints where each service lives (passwords hidden), how long a round trip takes,
and whether migrations still need to run. Exits with code 1 if anything fails.
"""
import time
import uuid

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


def _hide_password(url):
    if "@" not in url or "://" not in url:
        return url
    scheme, rest = url.split("://", 1)
    creds, host = rest.rsplit("@", 1)
    user = creds.split(":", 1)[0]
    return f"{scheme}://{user}:***@{host}"


class Command(BaseCommand):
    help = "Check that PostgreSQL and Redis from .env are reachable (and migrations are applied)."

    def handle(self, *args, **options):
        ok = self._check_database() & self._check_redis()
        if not ok:
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS("All services OK."))

    def _ms(self, start):
        return f"{(time.perf_counter() - start) * 1000:.0f} ms"

    def _check_database(self):
        db = settings.DATABASES["default"]
        where = db["NAME"] if db["ENGINE"].endswith("sqlite3") else f"{db.get('HOST')}:{db.get('PORT') or 5432}/{db['NAME']}"
        self.stdout.write(f"Database: {db['ENGINE'].rsplit('.', 1)[-1]} at {where}")
        try:
            start = time.perf_counter()
            with connection.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
            self.stdout.write(f"  connected, query round trip {self._ms(start)}")
            if connection.vendor == "postgresql":
                with connection.cursor() as cur:
                    cur.execute("SHOW server_version")
                    version = cur.fetchone()[0]
                # Ask the client side: behind a pooler (Neon "-pooler", PgBouncer) the server's
                # pg_stat_ssl describes the pooler's own link, not ours.
                ssl = bool(connection.connection.pgconn.ssl_in_use)
                self.stdout.write(f"  PostgreSQL {version}, TLS {'on' if ssl else 'off'}")
            executor = MigrationExecutor(connection)
            pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
            if pending:
                self.stdout.write(self.style.WARNING(
                    f"  {len(pending)} migration(s) not applied yet: run `python manage.py migrate`"))
            else:
                self.stdout.write("  all migrations applied")
            return True
        except Exception as exc:  # noqa: BLE001 - report any failure plainly
            self.stdout.write(self.style.ERROR(f"  FAILED: {exc}"))
            return False

    def _check_redis(self):
        url = getattr(settings, "REDIS_URL", "")
        if not url:
            self.stdout.write(self.style.WARNING(
                "Redis: REDIS_URL is empty, using in-memory layer and cache (one process only)"))
            return True
        self.stdout.write(f"Redis: {_hide_password(url)}")
        try:
            key = f"check_services:{uuid.uuid4().hex}"
            start = time.perf_counter()
            cache.set(key, "ok", 30)
            got = cache.get(key)
            cache.delete(key)
            if got != "ok":
                raise RuntimeError("cache read back the wrong value")
            self.stdout.write(f"  cache OK, set+get+delete {self._ms(start)}")

            layer = get_channel_layer()

            async def round_trip():
                channel = await layer.new_channel()
                await layer.send(channel, {"type": "check.ping"})
                return await layer.receive(channel)

            start = time.perf_counter()
            message = async_to_sync(round_trip)()
            if message.get("type") != "check.ping":
                raise RuntimeError("channel layer returned the wrong message")
            self.stdout.write(f"  channel layer OK, send+receive {self._ms(start)}")
            return True
        except Exception as exc:  # noqa: BLE001
            self.stdout.write(self.style.ERROR(f"  FAILED: {exc}"))
            return False
