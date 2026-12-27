from .identity import get_player


def current_player(request):
    return {"current_player": get_player(request)}
