from django import forms

from . import timecontrols


class CreateGameForm(forms.Form):
    time_control = forms.ChoiceField(
        choices=[(tc.key, tc.label) for tc in timecontrols.PRESETS],
        initial=timecontrols.DEFAULT_KEY,
    )
    color = forms.ChoiceField(
        choices=[("random", "Random"), ("white", "White"), ("black", "Black")],
        initial="random",
        label="Play as",
    )
    display_name = forms.CharField(max_length=40, required=False, label="Your name (optional)")


class JoinGameForm(forms.Form):
    display_name = forms.CharField(max_length=40, required=False, label="Your name (optional)")
