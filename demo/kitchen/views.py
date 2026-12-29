from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Quote


@require_POST
def reference(request, pk):
    """Demo: change what the numbers of this quote start with (QuoteLines.number_prefix)."""
    quote = get_object_or_404(Quote, pk=pk)
    quote.reference = request.POST.get("reference", "").strip()[:20]
    quote.save(update_fields=["reference"])
    return redirect(quote)


def index(request):
    first = Quote.objects.order_by("pk").first()
    return redirect(first) if first else redirect("admin:kitchen_quote_add")


BOOTSWATCH = [
    "cerulean", "cosmo", "cyborg", "darkly", "flatly", "journal", "litera", "lumen", "lux",
    "materia", "minty", "morph", "pulse", "quartz", "sandstone", "simplex", "sketchy", "slate",
    "solar", "spacelab", "superhero", "united", "vapor", "yeti", "zephyr",
]


def quote(request, pk):
    """The demo page. ?theme=bootstrap or ?theme=<bootswatch name>, ?dark=1 to try the theming."""
    theme = request.GET.get("theme", "")
    if theme not in ["", "bootstrap", *BOOTSWATCH]:
        theme = ""
    if theme == "bootstrap":
        bootstrap_css = "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css"
    elif theme:
        bootstrap_css = f"https://cdn.jsdelivr.net/npm/bootswatch@5.3.3/dist/{theme}/bootstrap.min.css"
    else:
        bootstrap_css = ""
    request.session["demo_page_theme"] = theme   # read by QuoteLines.environment_theme
    return render(request, "kitchen/quote.html", {
        "quote": get_object_or_404(Quote, pk=pk),
        "quotes": Quote.objects.order_by("pk"),
        "theme": theme,
        "themes": ["bootstrap", *BOOTSWATCH],
        "dark": request.GET.get("dark") == "1",
        "bootstrap_css": bootstrap_css,
    })
