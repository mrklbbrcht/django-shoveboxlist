from django import template
from django.conf import settings
from django.templatetags.static import static
from django.template.loader import render_to_string
from django.utils.html import format_html, format_html_join

from ..config import ShoveboxConfig, get_config

register = template.Library()

HTMX_URL = "https://cdn.jsdelivr.net/npm/htmx.org@2/dist/htmx.min.js"
MORPH_URL = "https://cdn.jsdelivr.net/npm/idiomorph@0.7/dist/idiomorph-ext.min.js"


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
    return render_to_string(config.template_name, config.build(request, parent), request=request)


@register.simple_tag
def shoveboxlist_media():
    """CSS and scripts. Set SHOVEBOXLIST_HTMX_URL / SHOVEBOXLIST_MORPH_URL to
    self-hosted copies (recommended in production) or to "" to load them yourself."""
    css = format_html('<link rel="stylesheet" href="{}">', static("shoveboxlist/shoveboxlist.css"))
    scripts = [
        getattr(settings, "SHOVEBOXLIST_HTMX_URL", HTMX_URL),
        getattr(settings, "SHOVEBOXLIST_MORPH_URL", MORPH_URL),
        static("shoveboxlist/shoveboxlist.js"),
    ]
    js = format_html_join("\n", '<script src="{}" defer></script>', ((s,) for s in scripts if s))
    return format_html("{}\n{}", css, js)
