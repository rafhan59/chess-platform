from django.utils.translation import gettext as _, gettext_lazy
import os

from django.conf import settings
from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.identity import get_player

from . import ratelimit, services, timecontrols
from .broadcast import send_on_commit
from .forms import CreateGameForm, JoinGameForm
from .jsstrings import js_strings
from .models import BoardStyle, GameStatus, PieceSet


def home(request):
    return render(request, "games/home.html", _home_context(CreateGameForm()))


# Quick-start cards on the home page. `cells` draws a tiny 4x4 picture per speed:
# "on" squares are the board, "hot" ones mark the speed's colour.
QUICK_MODES = [
    {"slug": "bullet", "title": gettext_lazy("Bullet"), "key": "1+0", "blurb": gettext_lazy("One minute each. Pure instinct.")},
    {"slug": "blitz", "title": gettext_lazy("Blitz"), "key": "3+2", "blurb": gettext_lazy("Three minutes, two seconds a move.")},
    {"slug": "rapid", "title": gettext_lazy("Rapid"), "key": "10+0", "blurb": gettext_lazy("Ten minutes. Time to think.")},
    {"slug": "classical", "title": gettext_lazy("Classical"), "key": "30+0", "blurb": gettext_lazy("Half an hour each. Slow and deep.")},
    {"slug": "unlimited", "title": gettext_lazy("No clock"), "key": "unlimited", "blurb": gettext_lazy("Take as long as you like.")},
]
_PATTERNS = {
    "bullet": "1000 0100 0010 0001",
    "blitz": "1010 0101 1010 0101",
    "rapid": "0110 1111 1111 0110",
    "classical": "1111 1001 1001 1111",
    "unlimited": "0000 0110 0110 0000",
}
_CELLS = {slug: ["hot" if ch == "1" else ("on" if i % 2 == (i // 4) % 2 else "")
                 for i, ch in enumerate(pattern.replace(" ", ""))]
          for slug, pattern in _PATTERNS.items()}
for _m in QUICK_MODES:
    _m["cells"] = _CELLS[_m["slug"]]
TIME_CARDS = [{"tc": tc, "cells": _CELLS[tc.category]} for tc in timecontrols.PRESETS]


def _home_context(form):
    return {"form": form, "time_cards": TIME_CARDS, "modes": QUICK_MODES}


def ads_txt(request):
    """Serve ads.txt for AdSense from the ADSENSE_ADS_TXT setting/env var."""
    line = os.environ.get("ADSENSE_ADS_TXT", "")
    if not line:
        raise Http404()
    return HttpResponse(line + "\n", content_type="text/plain")


def rules_page(request):
    return render(request, "games/rules.html", {"presets": timecontrols.PRESETS})


def _maybe_rename(player, name):
    name = (name or "").strip()
    if name and player.is_guest and name != player.display_name:
        player.display_name = name[:40]
        player.save(update_fields=["display_name"])


@require_POST
def create_game(request):
    form = CreateGameForm(request.POST)
    if not form.is_valid():
        return render(request, "games/home.html", _home_context(form), status=400)
    player = get_player(request)
    if not ratelimit.hit("create_game", ratelimit.client_key(request, player)):
        messages.error(request, _("You are creating games too quickly. Please wait a minute."))
        return redirect("home")
    _maybe_rename(player, form.cleaned_data["display_name"])
    game, raw_token = services.create_game(
        player, form.cleaned_data["time_control"], form.cleaned_data["color"]
    )
    return redirect("games:room", token=raw_token)


def _get_game_or_404(token):
    game = services.find_game_by_token(token)
    if game is None:
        raise Http404("Invalid invitation link")
    return game


def room(request, token):
    game = services.find_game_by_token(token)
    if game is None:
        return render(request, "games/unavailable.html",
                      {"reason": _("This invitation link is not valid.")}, status=404)
    player = get_player(request, create=False)
    seat = game.color_of(player)
    invite_url = request.build_absolute_uri(reverse("games:room", kwargs={"token": token}))

    if seat is not None:
        if game.status in (GameStatus.CANCELLED, GameStatus.EXPIRED):
            return render(request, "games/unavailable.html",
                          {"reason": _("This room was {status}.").format(status=game.get_status_display().lower())})
        return render(request, "games/game.html", {
            "game": game, "seat": seat, "invite_url": invite_url, "token": token,
            "is_creator": game.creator_id == player.id,
            "piece_sets": PieceSet.choices, "board_styles": BoardStyle.choices,
            "js_strings": js_strings(), "https_port": settings.LOCAL_HTTPS_PORT or 0,
        })

    if game.status == GameStatus.WAITING:
        return render(request, "games/join.html", {"game": game, "form": JoinGameForm(), "token": token})

    reasons = {
        GameStatus.ACTIVE: _("Both seats in this game are taken. Spectating is not available."),
        GameStatus.COMPLETED: _("This game has finished."),
        GameStatus.CANCELLED: _("The creator cancelled this room."),
        GameStatus.EXPIRED: _("This invitation has expired."),
    }
    return render(request, "games/unavailable.html", {"reason": reasons[game.status]}, status=403)


@require_POST
def join(request, token):
    game = _get_game_or_404(token)
    player = get_player(request)
    if not ratelimit.hit("join_game", ratelimit.client_key(request, player)):
        messages.error(request, _("Too many join attempts. Please wait a minute."))
        return redirect("games:room", token=token)
    form = JoinGameForm(request.POST)
    if form.is_valid():
        _maybe_rename(player, form.cleaned_data["display_name"])
    try:
        game, seat, started = services.join_game(game.id, player)
    except services.GameError as exc:
        return render(request, "games/unavailable.html", {"reason": exc.message}, status=409)
    if started:
        send_on_commit(game.id, "game_started", {})
    return redirect("games:room", token=token)


@require_POST
def cancel(request, token):
    game = _get_game_or_404(token)
    player = get_player(request, create=False)
    if player is None:
        raise Http404()
    try:
        services.cancel_game(game.id, player)
    except services.GameError as exc:
        messages.error(request, exc.message)
        return redirect("games:room", token=token)
    send_on_commit(game.id, "game_cancelled", {})
    messages.info(request, _("The room was cancelled."))
    return redirect("home")
