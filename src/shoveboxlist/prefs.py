"""Per-user settings of a shoveboxlist: height, language, light/dark, theme, density.

Every setting has an empty default that means "as the environment": the active
Django language, the page's Bootstrap theme / colour mode or the operating
system's, and the project defaults (SHOVEBOXLIST_THEME).
"""

from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _

SESSION_KEY = "shoveboxlist_prefs"

HEIGHTS = [
    ("", _("Automatic (the whole list)")),
    ("300px", "300 px"),
    ("450px", "450 px"),
    ("600px", "600 px"),
    ("50vh", _("Half the window")),
    ("75vh", _("Three quarters of the window")),
    ("90vh", _("Almost the whole window")),
]
MODES = [("", _("As the environment")), ("light", _("Light")), ("dark", _("Dark"))]
WIDTHS = [
    ("", _("As the page")),
    ("full", _("Full width of the window")),
    ("custom", _("Adjustable: drag the lower-right corner")),
]
TEXT_EDITING = [
    ("", _("Keep the height of the records")),
    ("grow", _("Grow while editing")),
]
HEADER_SIZES = [
    ("", _("As the records")),
    ("small", _("Smaller")),
    ("large", _("Larger")),
]
DENSITIES = [
    ("", _("Normal")),
    ("compact", _("Compact")),
    ("touch", _("Touch (tablet, smartphone)")),
]


def theme_choices():
    themes = [("", _("As the environment")), ("builtin", _("Built-in")), ("bootstrap", _("Bootstrap / Bootswatch"))]
    for name in getattr(settings, "SHOVEBOXLIST_THEMES", []):   # your own themes/<name>.css
        themes.append((name, name))
    return themes


def language_choices():
    return [("", _("As the environment"))] + [(code, name) for code, name in settings.LANGUAGES]


class PreferencesForm(forms.Form):
    width = forms.ChoiceField(label=_("Width of the list"), choices=WIDTHS, required=False)
    height = forms.ChoiceField(label=_("Height of the list"), choices=HEIGHTS, required=False)
    density = forms.ChoiceField(label=_("Density"), choices=DENSITIES, required=False,
                                help_text=_("Touch: larger records, grips and buttons; long-press opens the menu."))
    header_size = forms.ChoiceField(label=_("Size of the column titles"), choices=HEADER_SIZES, required=False)
    text_editing = forms.ChoiceField(
        label=_("Long texts in the list"), choices=TEXT_EDITING, required=False,
        help_text=_("The tooltip shows the whole text; double-click a record for the popup editor."))
    language = forms.ChoiceField(label=_("Language"), choices=language_choices, required=False)
    mode = forms.ChoiceField(label=_("Light or dark"), choices=MODES, required=False)
    theme = forms.ChoiceField(label=_("Theme"), choices=theme_choices, required=False)


# custom_width: the width (px) the user dragged the list to; kept apart from the form.
FIELDS = list(PreferencesForm.base_fields) + ["custom_width"]


def _user(request):
    user = getattr(request, "user", None)
    return user if user is not None and user.is_authenticated else None


def _raw(request, name: str) -> dict | None:
    """What is stored for this user and list, or None when nothing is."""
    if request is None:
        return None
    if user := _user(request):
        from .models import Preference

        row = Preference.objects.filter(user=user, list=name).first()
        return row.data if row else None
    if hasattr(request, "session"):
        return request.session.get(SESSION_KEY, {}).get(name)
    return None


def load(request, name: str, defaults: dict | None = None) -> dict:
    """The user's settings; ``defaults`` (ShoveboxConfig.default_preferences) apply
    until the user has saved settings of their own."""
    stored = _raw(request, name)
    data = stored if stored is not None else dict(defaults or {})
    return {key: str(data.get(key, "") or "") for key in FIELDS}


def save(request, name: str, data: dict, defaults: dict | None = None) -> None:
    current = load(request, name, defaults)
    current.update({key: data[key] or "" for key in data if key in FIELDS})
    data = current
    if user := _user(request):
        from .models import Preference

        Preference.objects.update_or_create(user=user, list=name, defaults={"data": data})
    else:
        all_prefs = dict(request.session.get(SESSION_KEY, {}))
        all_prefs[name] = data
        request.session[SESSION_KEY] = all_prefs


def save_width(request, name: str, width: int, defaults: dict | None = None) -> None:
    """Remember the width the user dragged the list to (and keep it adjustable)."""
    save(request, name, {"width": "custom", "custom_width": str(int(width))}, defaults)
