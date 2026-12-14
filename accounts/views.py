from django.contrib.auth import login
from django.shortcuts import redirect, render

from .forms import SignUpForm
from .identity import get_player


def signup(request):
    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            guest = get_player(request, create=False)
            login(request, user)
            # login() keeps session data, so a guest's games move to the new account.
            if guest is not None:
                request.session["player_id"] = str(guest.id)
            get_player(request)
            return redirect("home")
    else:
        form = SignUpForm()
    return render(request, "accounts/signup.html", {"form": form})
