from shoveboxlist import Column, Computed, ShoveboxConfig

from .models import QuoteLine


class QuoteLines(ShoveboxConfig):
    model = QuoteLine
    parent_field = "quote"
    url_namespace = "kitchen:quotelines"   # the urls are included inside the "kitchen" app
    max_level = 6
    types = dict(QuoteLine.RecordType.choices)
    columns = [
        Column("article", width="11ch", visible_for="N"),
        Column("description", shrinkable=True),
        Column("unit_type", label="Type", width="6ch", visible_for="N", show_value=True),
        Column("unit", width="6ch", visible_for="N"),
        Column("quantity", label="Qty", width="8ch", visible_for="N"),
        Column("unit_price", label="Price", width="10ch", visible_for="N"),
        Computed("amount", width="11ch", visible_for="N", subtotal=True, total=True),
    ]
