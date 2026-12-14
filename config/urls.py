from django.contrib import admin
from django.urls import include, path

from games import views as game_views

urlpatterns = [
    path("", game_views.home, name="home"),
    path("rules/", game_views.rules_page, name="rules"),
    path("ads.txt", game_views.ads_txt),
    path("i18n/", include("django.conf.urls.i18n")),
    path("game/", include("games.urls")),
    path("accounts/", include("accounts.urls")),
    path("admin/", admin.site.urls),
]
