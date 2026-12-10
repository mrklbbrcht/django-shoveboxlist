from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from .models import Quote, QuoteLine
from .shovebox import QuoteLines


class QuoteLinesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.quote = Quote.objects.create(description="Test kitchen")
        rows = [
            (0, "T", "Materials", 0, 0),
            (1, "N", "Base cabinet", 2, "80.00"),
            (1, "N", "Door", 5, "11.00"),
            (0, "C", "Prices without VAT", 0, 0),
        ]
        for i, (level, kind, text, qty, price) in enumerate(rows):
            QuoteLine.objects.create(
                quote=cls.quote, position=i, level=level, recordtype=kind,
                description=text, quantity=qty, unit_price=price,
            )

    def test_build_numbers_and_totals(self):
        ctx = QuoteLines.build(None, self.quote)
        self.assertEqual([r.number for r in ctx["rows"]], ["1", "1.1", "1.2", "2"])
        amount = [c for c in ctx["rows"][0].cells if c.column.name == "amount"][0]
        self.assertIn("is-subtotal", amount.css)
        self.assertEqual(ctx["footer"][-1].column.name, "amount")
        self.assertTrue(ctx["footer"][-1].text)

    def test_hidden_cells_are_merged_into_description(self):
        ctx = QuoteLines.build(None, self.quote)
        comment = ctx["rows"][3]
        description = [c for c in comment.cells if c.column.name == "description"][0]
        # article + description + type, unit, qty, price, amount
        self.assertEqual(description.span, 7)
        self.assertEqual(len(comment.cells), 1)

    def test_collapsed_branch_is_hidden(self):
        QuoteLine.objects.filter(description="Materials").update(collapsed=True)
        ctx = QuoteLines.build(None, self.quote)
        self.assertEqual([r.number for r in ctx["rows"]], ["1", "2"])

    def test_list_endpoint_renders_fragment(self):
        url = reverse("kitchen:quotelines:list", kwargs={"parent_pk": self.quote.pk})
        response = self.client.get(url)
        self.assertContains(response, 'role="treegrid"')
        self.assertContains(response, 'aria-level="2"')

    def test_page_renders(self):
        response = self.client.get(self.quote.get_absolute_url())
        self.assertContains(response, "Base cabinet")
        self.assertContains(response, "shoveboxlist.css")
