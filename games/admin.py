from django.contrib import admin

from .models import DrawOffer, Game, GameEvent, Move


class MoveInline(admin.TabularInline):
    model = Move
    extra = 0
    fields = ("ply", "color", "san", "uci", "player", "created_at")
    readonly_fields = fields
    can_delete = False


@admin.register(Game)
class GameAdmin(admin.ModelAdmin):
    list_display = ("id", "white", "black", "status", "time_control", "result", "termination", "created_at")
    list_filter = ("status", "time_control", "termination")
    search_fields = ("white__display_name", "black__display_name")
    readonly_fields = ("id", "invite_token_hash", "created_at", "started_at", "completed_at", "fen", "ply")
    list_select_related = ("white", "black")
    inlines = [MoveInline]


@admin.register(GameEvent)
class GameEventAdmin(admin.ModelAdmin):
    list_display = ("game", "type", "actor", "created_at")
    list_filter = ("type",)


@admin.register(DrawOffer)
class DrawOfferAdmin(admin.ModelAdmin):
    list_display = ("game", "offered_by", "status", "created_at")
