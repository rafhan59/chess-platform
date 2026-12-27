import unicodedata

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from . import timecontrols

NAME_REQUIRED = _("Please enter your name.")


def validate_visible_name(value):
    """Reject names made only of characters that show nothing (e.g. zero-width spaces)."""
    if all(unicodedata.category(ch)[0] in "CZ" for ch in value):
        raise ValidationError(NAME_REQUIRED, code="required")


class NameForm(forms.Form):
    """The player's name: always required, there is no other way to say who you are."""

    display_name = forms.CharField(
        max_length=40,
        label=_("Your name"),
        validators=[validate_visible_name],
        error_messages={"required": NAME_REQUIRED},
        # data-required: text for the browser's "fill in this field" bubble (script in base.html).
        widget=forms.TextInput(attrs={"placeholder": _("Your name"), "autocomplete": "nickname",
                                      "pattern": r".*\S.*", "data-required": NAME_REQUIRED}),
    )


class CreateGameForm(NameForm):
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


class JoinGameForm(NameForm):
    pass
