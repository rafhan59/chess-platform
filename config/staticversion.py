"""Static files storage that puts a version in every URL: site.css?v=1a2b3c4d.

Browsers keep static files for days. The version comes from the file's content, so a
changed file gets a new address and visitors never see a new page with an old stylesheet.
"""
import hashlib
import os
from functools import lru_cache

from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import StaticFilesStorage


@lru_cache(maxsize=512)
def _digest(path, mtime_ns):  # mtime_ns: re-read the file after it changes
    with open(path, "rb") as f:
        return hashlib.md5(f.read(), usedforsecurity=False).hexdigest()[:8]


class VersionedStaticFilesStorage(StaticFilesStorage):
    def url(self, name):
        url = super().url(name)
        path = finders.find(name) if name else None
        if not path or not os.path.isfile(path):
            return url
        return f"{url}?v={_digest(path, os.stat(path).st_mtime_ns)}"
