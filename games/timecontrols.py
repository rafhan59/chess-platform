"""Time-control presets. `5+3` means 5 minutes per player plus 3 seconds per move."""
from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _

CATEGORY_LABELS = {"bullet": _("Bullet"), "blitz": _("Blitz"), "rapid": _("Rapid"),
                   "classical": _("Classical"), "unlimited": _("No clock")}


@dataclass(frozen=True)
class TimeControl:
    key: str
    label: str
    base_seconds: int | None  # None = unlimited
    increment_seconds: int = 0

    @property
    def category(self):
        if self.base_seconds is None:
            return "unlimited"
        # Same estimate lichess/FIDE-style sites use: base + 40 * increment.
        estimate = self.base_seconds + 40 * self.increment_seconds
        if estimate < 180:
            return "bullet"
        if estimate < 480:
            return "blitz"
        if estimate < 1500:
            return "rapid"
        return "classical"

    @property
    def category_label(self):
        return CATEGORY_LABELS[self.category]


PRESETS = [
    TimeControl("unlimited", "Unlimited", None),
    TimeControl("1+0", "1+0 Bullet", 60, 0),
    TimeControl("2+1", "2+1 Bullet", 120, 1),
    TimeControl("3+0", "3+0 Blitz", 180, 0),
    TimeControl("3+2", "3+2 Blitz", 180, 2),
    TimeControl("5+0", "5+0 Blitz", 300, 0),
    TimeControl("5+3", "5+3 Blitz", 300, 3),
    TimeControl("10+0", "10+0 Rapid", 600, 0),
    TimeControl("15+10", "15+10 Rapid", 900, 10),
    TimeControl("30+0", "30+0 Classical", 1800, 0),
]
BY_KEY = {tc.key: tc for tc in PRESETS}
DEFAULT_KEY = "10+0"


def get(key):
    return BY_KEY.get(key)
