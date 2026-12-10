from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase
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


class EditingTests(TestCase):
    """Phase 2: autosave per field, shoving, record type, popup editor, versions."""

    @classmethod
    def setUpTestData(cls):
        cls.quote = Quote.objects.create(description="Test kitchen")
        rows = [
            (0, "T", "Materials", 0, 0),
            (1, "T", "Wood", 0, 0),
            (2, "N", "Base cabinet", 2, "80.00"),
            (2, "N", "Door", 5, "11.00"),
            (1, "N", "Handle", 1, "3.00"),
        ]
        cls.lines = [
            QuoteLine.objects.create(
                quote=cls.quote, position=i, level=level, recordtype=kind,
                description=text, quantity=qty, unit_price=price,
            )
            for i, (level, kind, text, qty, price) in enumerate(rows)
        ]

    def url(self, name, line=None, **kwargs):
        kwargs["parent_pk"] = self.quote.pk
        if line is not None:
            kwargs["pk"] = line.pk
        return reverse(f"kitchen:quotelines:{name}", kwargs=kwargs)

    def levels(self):
        return list(QuoteLine.objects.order_by("position").values_list("level", flat=True))

    def test_field_autosave_returns_out_of_band_totals(self):
        door = self.lines[3]
        response = self.client.post(
            self.url("field", door, field="quantity"), {"quantity": "10", "version": 0},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        door.refresh_from_db()
        self.assertEqual(door.quantity, Decimal("10"))
        self.assertEqual(door.version, 1)
        content = response.content.decode()
        self.assertIn('hx-swap-oob="true"', content)
        self.assertIn("110.00", content)           # the door's new amount
        self.assertIn("273.00", content)           # grand total 160 + 110 + 3
        self.assertIn(f'id="sbl-quotelines-{self.quote.pk}-r{door.pk}-v"', content)

    def test_field_validation_error_is_422_with_message(self):
        response = self.client.post(
            self.url("field", self.lines[3], field="quantity"), {"quantity": "abc", "version": 0}
        )
        self.assertEqual(response.status_code, 422)
        self.assertContains(response, "has-error", status_code=422)

    def test_only_configured_columns_are_editable(self):
        response = self.client.post(
            self.url("field", self.lines[3], field="quote"), {"quote": 1, "version": 0}
        )
        self.assertEqual(response.status_code, 404)

    def test_version_conflict(self):
        response = self.client.post(
            self.url("field", self.lines[3], field="quantity"), {"quantity": "7", "version": 5}
        )
        self.assertEqual(response.status_code, 409)
        self.assertIn("sbl:conflict", response["HX-Trigger"])
        self.lines[3].refresh_from_db()
        self.assertEqual(self.lines[3].quantity, Decimal("5"))

    def test_shove_branch(self):
        # "Wood" (level 1) to level 0: its children come along
        self.client.post(self.url("level", self.lines[1]), {"level": 0, "version": 0})
        self.assertEqual(self.levels(), [0, 0, 1, 1, 1])

    def test_shove_respects_level_rule(self):
        # "Handle" (level 1) to 5: at most one deeper than "Door" (2) -> 3
        response = self.client.post(self.url("level", self.lines[4]), {"level": 5, "version": 0})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'role="treegrid"')
        self.assertEqual(self.levels(), [0, 1, 2, 2, 3])

    def test_shove_only_the_record(self):
        # "Door" to level 3 without children (it has none): a plain move
        self.client.post(self.url("level", self.lines[3]), {"level": 3, "version": 0, "only": "1"})
        self.assertEqual(self.levels(), [0, 1, 2, 3, 1])

    def test_record_type(self):
        handle = self.lines[4]
        self.client.post(self.url("type", handle), {"type": "C", "version": 0})
        handle.refresh_from_db()
        self.assertEqual(handle.recordtype, "C")
        bad = self.client.post(self.url("type", handle), {"type": "X", "version": 1})
        self.assertEqual(bad.status_code, 400)

    def test_popup_editor(self):
        handle = self.lines[4]
        form = self.client.get(self.url("edit", handle))
        self.assertContains(form, "<form")
        response = self.client.post(self.url("edit", handle), {
            "version": 0, "recordtype": "N", "article": "A1", "description": "Knob",
            "unit_type": "FQ", "unit": 1, "quantity": "2", "unit_price": "3.50",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("sbl:closeDialog", response["HX-Trigger"])
        handle.refresh_from_db()
        self.assertEqual((handle.description, handle.quantity), ("Knob", Decimal("2")))

    def test_popup_editor_invalid(self):
        response = self.client.post(self.url("edit", self.lines[4]), {
            "version": 0, "recordtype": "N", "unit_type": "XX", "unit": 1,
            "quantity": "2", "unit_price": "1",
        })
        self.assertEqual(response.status_code, 422)

    def test_read_only_when_can_edit_is_false(self):
        original = QuoteLines.can_edit
        QuoteLines.can_edit = classmethod(lambda cls, request, parent: False)
        try:
            response = self.client.post(self.url("level", self.lines[1]), {"level": 0})
            self.assertEqual(response.status_code, 403)
            page = self.client.get(self.url("list"))
            self.assertNotContains(page, "sbl-shove")
        finally:
            QuoteLines.can_edit = original


class StructureTests(TestCase):
    """Phase 3: insert, delete, move, clipboard (copy/cut/paste)."""

    def setUp(self):
        self.quote = Quote.objects.create(description="Kitchen A")
        self.other = Quote.objects.create(description="Kitchen B")
        rows = [  # 1 Materials / 1.1 Base / 1.2 Door / 2 Labour / 2.1 Assembly
            (0, "T", "Materials"), (1, "N", "Base"), (1, "N", "Door"),
            (0, "T", "Labour"), (1, "N", "Assembly"),
        ]
        self.lines = {
            text: QuoteLine.objects.create(
                quote=self.quote, position=(i + 1) * 10, level=level, recordtype=kind, description=text)
            for i, (level, kind, text) in enumerate(rows)
        }
        QuoteLine.objects.create(quote=self.other, position=10, level=0, recordtype="T", description="Other")

    def url(self, name, quote=None):
        return reverse(f"kitchen:quotelines:{name}", kwargs={"parent_pk": (quote or self.quote).pk})

    def outline(self, quote=None):
        lines = QuoteLine.objects.filter(quote=quote or self.quote).order_by("position")
        return [(line.level, line.description) for line in lines]

    def pk(self, text):
        return str(self.lines[text].pk)

    def test_insert_after_and_before(self):
        response = self.client.post(self.url("insert"), {"target": self.pk("Door"), "place": "after"})
        self.assertContains(response, "data-autofocus")
        self.assertEqual(self.outline()[3], (1, ""))
        self.client.post(self.url("insert"), {"target": self.pk("Labour"), "place": "before"})
        self.assertEqual([lvl for lvl, _ in self.outline()], [0, 1, 1, 1, 0, 0, 1])

    def test_insert_after_title_becomes_first_child(self):
        self.client.post(self.url("insert"), {"target": self.pk("Materials"), "place": "after"})
        self.assertEqual(self.outline()[1], (1, ""))

    def test_insert_into_empty_list(self):
        empty = Quote.objects.create(description="Empty")
        self.client.post(self.url("insert", empty), {"target": ""})
        self.assertEqual(self.outline(empty), [(0, "")])

    def test_delete_keeps_tree_valid(self):
        response = self.client.post(self.url("delete"), {"ids": self.pk("Materials")})
        self.assertContains(response, 'data-deleted="1"')
        self.assertEqual(self.outline(), [(0, "Base"), (0, "Door"), (0, "Labour"), (1, "Assembly")])

    def test_move_branch(self):
        self.client.post(self.url("move"), {
            "ids": self.pk("Labour"), "target": self.pk("Materials"), "place": "before"})
        self.assertEqual(self.outline(), [
            (0, "Labour"), (1, "Assembly"), (0, "Materials"), (1, "Base"), (1, "Door")])

    def test_move_item_into_other_section(self):
        response = self.client.post(self.url("move"), {
            "ids": self.pk("Base"), "target": self.pk("Assembly"), "place": "after"})
        self.assertContains(response, "data-select")
        self.assertEqual(self.outline()[-1], (1, "Base"))

    def test_move_into_own_branch_is_refused(self):
        response = self.client.post(self.url("move"), {
            "ids": self.pk("Materials"), "target": self.pk("Door"), "place": "after"})
        self.assertEqual(response.status_code, 400)

    def test_copy_paste_with_branch(self):
        self.client.post(self.url("clipboard"), {"op": "copy", "ids": self.pk("Labour")})
        self.client.post(self.url("paste"), {"target": self.pk("Door"), "place": "after"})
        # between "Door" (1) and "Labour" (0) the copied title keeps its own level
        self.assertEqual(self.outline(), [
            (0, "Materials"), (1, "Base"), (1, "Door"), (0, "Labour"), (1, "Assembly"),
            (0, "Labour"), (1, "Assembly")])
        # copy stays on the clipboard: paste again at the end
        self.client.post(self.url("paste"), {"target": ""})
        self.assertEqual(len(self.outline()), 9)

    def test_cut_paste_into_other_quote(self):
        response = self.client.post(self.url("clipboard"), {"op": "cut", "ids": self.pk("Materials")})
        self.assertContains(response, "is-cut")
        self.client.post(self.url("paste", self.other), {"target": "", "place": "after"})
        self.assertEqual(self.outline(), [(0, "Labour"), (1, "Assembly")])
        self.assertEqual(self.outline(self.other), [(0, "Other"), (0, "Materials"), (1, "Base"), (1, "Door")])
        empty = self.client.post(self.url("paste", self.other), {"target": ""})
        self.assertEqual(empty.status_code, 400)   # a cut is pasted once

    def test_paste_with_empty_clipboard(self):
        response = self.client.post(self.url("paste"), {"target": ""})
        self.assertEqual(response.status_code, 400)

    def test_clipboard_follows_the_user_across_browsers(self):
        user = User.objects.create_user("mark", password="not-used")
        first, second = Client(), Client()       # two browsers, two sessions
        first.force_login(user)
        second.force_login(user)
        first.post(self.url("clipboard"), {"op": "copy", "ids": self.pk("Labour")})
        response = second.post(self.url("paste", self.other), {"target": ""})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.outline(self.other), [(0, "Other"), (0, "Labour"), (1, "Assembly")])

    def test_anonymous_clipboard_is_per_session(self):
        self.client.post(self.url("clipboard"), {"op": "copy", "ids": self.pk("Labour")})
        response = Client().post(self.url("paste", self.other), {"target": ""})
        self.assertEqual(response.status_code, 400)
