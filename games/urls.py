from django.urls import path

from . import views

app_name = "games"

urlpatterns = [
    path("new/", views.create_game, name="create"),
    path("<str:token>/", views.room, name="room"),
    path("<str:token>/join/", views.join, name="join"),
    path("<str:token>/cancel/", views.cancel, name="cancel"),
]
