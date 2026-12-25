from django import forms
from django.utils.translation import gettext_lazy as _

from . import timecontrols


class CreateGameForm(forms.Form):
    time_control = forms.ChoiceField(
        choices=[(tc.key, tc.label) for tc in timecontrols.PRESETS],
        initial=timecontrols.DEFAULT_KEY,
        widget=forms.RadioSelect,
    )
    color = forms.ChoiceField(
        choices=[("random", _("Random")), ("white", _("White")), ("black", _("Black"))],
        initial="random",
        label=_("Play as"),
        widget=forms.RadioSelect,
    )
    display_name = forms.CharField(max_length=40, required=False, label=_("Your name (optional)"),
                                   widget=forms.TextInput(attrs={"placeholder": _("Your name"), "autocomplete": "nickname"}))


class JoinGameForm(forms.Form):
    display_name = forms.CharField(max_length=40, required=False, label=_("Your name (optional)"))
