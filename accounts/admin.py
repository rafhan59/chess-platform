from django.contrib import admin

from .models import Player


@admin.register(Player)
class PlayerAdmin(admin.ModelAdmin):
    list_display = ("display_name", "user", "created_at", "last_seen_at")
    search_fields = ("display_name", "user__username")
    readonly_fields = ("id", "created_at", "last_seen_at")
