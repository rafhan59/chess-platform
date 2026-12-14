from .identity import get_player


def current_player(request):
    # Do not create a player just to render a page.
    return {"current_player": get_player(request, create=False)}
