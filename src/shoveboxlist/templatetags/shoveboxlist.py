import re

from django import template
from django.conf import settings
from django.templatetags.static import static
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.html import format_html, format_html_join

from .. import prefs
from ..config import ShoveboxConfig, get_config

register = template.Library()

HTMX_URL = "https://cdn.jsdelivr.net/npm/htmx.org@2/dist/htmx.min.js"


@register.simple_tag(takes_context=True)
def shoveboxlist(context, config, parent):
    """Render a shoveboxlist: ``{% shoveboxlist "quotelines" quote %}``.

    ``config`` is the registry name of a ShoveboxConfig subclass, or the class itself.
    """
    if isinstance(config, str):
        config = get_config(config)
    if not (isinstance(config, type) and issubclass(config, ShoveboxConfig)):
        raise template.TemplateSyntaxError("shoveboxlist expects a ShoveboxConfig or its name.")
    request = context.get("request")
    if not config.has_permission(request, parent):
        return ""
    language = prefs.load(request, config.name)["language"] or translation.get_language()
    with translation.override(language):
        return render_to_string(config.template_name, config.build(request, parent), request=request)


@register.simple_tag
def shoveboxlist_media(theme=None):
    """CSS and scripts: ``{% shoveboxlist_media %}`` or ``{% shoveboxlist_media theme="bootstrap" %}``.

    theme: an extra stylesheet static/shoveboxlist/themes/<theme>.css of your own.
    Which theme a list shows is the user's setting, else SHOVEBOXLIST_THEME
    ("bootstrap", one of SHOVEBOXLIST_THEMES, or empty for the built-in look).
    Set SHOVEBOXLIST_HTMX_URL to a self-hosted copy of htmx 2 (recommended in
    production), or to "" when the page already loads htmx."""
    if theme is None:
        theme = getattr(settings, "SHOVEBOXLIST_THEME", "")
    # The Bootstrap theme is always loaded: it only applies to lists with
    # data-sbl-theme="bootstrap" (the default theme, or a user's choice).
    sheets = [static("shoveboxlist/shoveboxlist.css"), static("shoveboxlist/themes/bootstrap.css")]
    extra = list(getattr(settings, "SHOVEBOXLIST_THEMES", []))
    if theme and theme not in ("bootstrap", "builtin") and theme not in extra:
        extra.append(theme)
    for name in extra:
        if not re.fullmatch(r"[a-z0-9_-]+", name):
            raise template.TemplateSyntaxError(f"Invalid shoveboxlist theme name: {name!r}")
        sheets.append(static(f"shoveboxlist/themes/{name}.css"))
    css = format_html_join("\n", '<link rel="stylesheet" href="{}">', ((s,) for s in sheets))
    scripts = [
        getattr(settings, "SHOVEBOXLIST_HTMX_URL", HTMX_URL),
        static("shoveboxlist/vendor/Sortable.min.js"),
        static("shoveboxlist/shoveboxlist.js"),
    ]
    js = format_html_join("\n", '<script src="{}" defer></script>', ((s,) for s in scripts if s))
    return format_html("{}\n{}", css, js)
