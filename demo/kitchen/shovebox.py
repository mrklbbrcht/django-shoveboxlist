from django.utils.translation import gettext_lazy as _

from shoveboxlist import Column, Computed, ShoveboxConfig

from .forms import QuoteLineForm
from .models import QuoteLine


class QuoteLines(ShoveboxConfig):
    model = QuoteLine
    parent_field = "quote"
    form = QuoteLineForm          # widgets, validation, labels and the popup: from the form
    url_namespace = "kitchen:quotelines"   # the urls are included inside the "kitchen" app
    max_level = 6
    number_width = "18ch"         # room for a number on the deepest level: 1.1.2.1.10.1.12
    insert_focus = "description"            # start typing right after inserting a record
    types = dict(QuoteLine.RecordType.choices)
    # Until a user saves their own settings: a list they can widen or narrow by dragging
    # its lower-right corner (remembered per user).
    default_preferences = {"width": "custom", "custom_width": "1100"}
    columns = [
        Column("article", width="11ch", visible_for="N", hide_below="44rem"),
        Column("description", shrinkable=True),
        Column("unit_type", width="6ch", visible_for="N", show_value=True, hide_below="38rem"),
        Column("unit", width="6ch", visible_for="N", hide_below="32rem"),
        Column("quantity", width="8ch", visible_for="N", hide_below="24rem"),
        Column("unit_price", width="10ch", visible_for="N", hide_below="28rem"),
        Computed("amount", label=_("Amount"), width="11ch", visible_for="N", subtotal=True, total=True),
    ]

    @classmethod
    def number_prefix(cls, request, parent):
        return f"{parent.reference}." if parent.reference else ""

    @classmethod
    def environment_theme(cls, request):
        # The demo page can switch between its own look and Bootstrap/Bootswatch:
        # follow it (see views.quote). A real project sets SHOVEBOXLIST_THEME instead.
        if request is not None and getattr(request, "session", {}).get("demo_page_theme"):
            return "bootstrap"
        return super().environment_theme(request)
