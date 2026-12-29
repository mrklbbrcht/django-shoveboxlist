from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse

from unittest import mock

import shoveboxlist
from shoveboxlist import undo
from shoveboxlist.export import export_rows
from shoveboxlist.models import UndoStep
from shoveboxlist.signals import records_changed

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
        self.assertEqual([r.number for r in ctx["rows"]], ["1", "1.1", "1.2", ""])
        amount = [c for c in ctx["rows"][0].cells if c.column.name == "amount"][0]
        self.assertIn("is-subtotal", amount.css)
        self.assertEqual(ctx["footer"][-1].column.name, "amount")
        self.assertTrue(ctx["footer"][-1].text)

    def test_number_prefix(self):
        self.quote.reference = "143A"
        ctx = QuoteLines.build(None, self.quote)
        self.assertEqual([r.number for r in ctx["rows"]], ["143A.1", "143A.1.1", "143A.1.2", ""])
        self.assertIn("calc(var(--sbl-num-w, 18ch) + 5ch)", ctx["grid"])
        _, rows, _ = export_rows(QuoteLines, None, self.quote)
        self.assertEqual([r["number"] for r in rows], ["143A.1", "143A.1.1", "143A.1.2", ""])

    def test_reference_form_of_the_demo(self):
        url = reverse("kitchen:reference", args=[self.quote.pk])
        page = self.client.post(url, {"reference": " 143A "}, follow=True)
        self.assertContains(page, 'data-number-prefix="143A."')
        self.assertContains(page, '<span class="sbl-number">143A.1.1</span>')

    def test_every_type_numbered_when_unnumbered_types_is_empty(self):
        with mock.patch.object(QuoteLines, "unnumbered_types", ""):
            ctx = QuoteLines.build(None, self.quote)
        self.assertEqual([r.number for r in ctx["rows"]], ["1", "1.1", "1.2", "2"])

    def test_comment_and_back_renumbers_the_list(self):
        cabinet = QuoteLine.objects.get(description="Base cabinet")
        url = reverse("kitchen:quotelines:type", kwargs={"parent_pk": self.quote.pk, "pk": cabinet.pk})
        for version, (kind, expected) in enumerate(
                [("C", ["1", "", "1.1", ""]), ("N", ["1", "1.1", "1.2", ""])]):
            response = self.client.post(url, {"type": kind, "version": version})
            self.assertEqual(response.status_code, 200)
            ctx = QuoteLines.build(None, self.quote)
            self.assertEqual([r.number for r in ctx["rows"]], expected)

    def test_unnumbered_record_in_the_html(self):
        url = reverse("kitchen:quotelines:list", kwargs={"parent_pk": self.quote.pk})
        response = self.client.get(url)
        self.assertContains(response, 'data-unnumbered="0"', count=1)
        self.assertContains(response, 'aria-label="Level of this record (Comment)"', count=1)
        self.assertContains(response, 'aria-label="Level of 1.2"', count=1)

    def test_export_leaves_the_number_of_a_comment_empty(self):
        _headers, rows, _totals = export_rows(QuoteLines, None, self.quote)
        self.assertEqual([r["number"] for r in rows], ["1", "1.1", "1.2", ""])

    def test_templates_have_no_multiline_short_comments(self):
        # Django shows a {# #} comment that spans lines as text (it was in dialog_crispy.html)
        folder = Path(shoveboxlist.__file__).parent / "templates"
        for template in folder.rglob("*.html"):
            for line in template.read_text(encoding="utf-8").splitlines():
                self.assertEqual(line.count("{#"), line.count("#}"), f"{template.name}: {line}")

    def test_previous_type_is_the_reverse_of_next_type(self):
        for key in QuoteLines.types:
            self.assertEqual(QuoteLines.next_type(QuoteLines.previous_type(key)), key)
            self.assertEqual(QuoteLines.previous_type(QuoteLines.next_type(key)), key)
        ctx = QuoteLines.build(None, self.quote)
        self.assertEqual(ctx["rows"][0].previous_type, QuoteLines.previous_type("T"))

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
        self.assertEqual([r.number for r in ctx["rows"]], ["1", ""])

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
        self.assertContains(response, "data-error", count=1, status_code=422)   # the script looks for it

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

    def test_insert_focuses_the_configured_column(self):
        self.assertContains(self.client.post(self.url("insert")), 'data-autofocus="description"', count=1)
        with mock.patch.object(QuoteLines, "insert_focus", None):
            self.assertContains(self.client.post(self.url("insert")), 'data-autofocus=""', count=1)

    def test_insert_focus_must_be_a_column(self):
        with mock.patch.object(QuoteLines, "insert_focus", "nonsense"), \
                mock.patch.object(QuoteLines, "_bound", False):
            with self.assertRaisesMessage(ValueError, "nonsense"):
                QuoteLines.prepare()

    def test_insert_into_empty_list(self):
        empty = Quote.objects.create(description="Empty")
        self.client.post(self.url("insert", empty), {"target": ""})
        self.assertEqual(self.outline(empty), [(0, "")])

    def test_delete_keeps_tree_valid(self):
        response = self.client.post(self.url("delete"), {"ids": self.pk("Materials")})
        self.assertContains(response, 'data-deleted="1"')
        self.assertEqual(self.outline(), [(0, "Base"), (0, "Door"), (0, "Labour"), (1, "Assembly")])

    def test_print_page_has_every_record_and_the_totals(self):
        self.client.post(self.url("toggle_all"), {"collapsed": "1"})
        QuoteLine.objects.filter(description="Door").update(quantity=2, unit_price="10.00")
        response = self.client.get(self.url("print"))
        content = response.content.decode()
        for text in ["Materials", "Base", "Door", "Labour", "Assembly"]:   # collapsed ones too
            self.assertIn(text, content)
        self.assertIn('class="type-T"', content)
        self.assertIn("<tfoot>", content)
        self.assertIn("20", content)
        self.assertIn('"load"', content)                     # opens the print dialog by itself
        self.assertNotContains(self.client.get(self.url("print") + "?autoprint=0"), '"load"')

    def test_print_popup_only_when_configured(self):
        response = self.client.get(self.url("print") + "?popup=1")
        self.assertContains(response, "<!DOCTYPE html>")    # no popup set: the page
        with mock.patch.object(QuoteLines, "print_popup_template", "shoveboxlist/dialog.html"):
            response = self.client.get(self.url("print") + "?popup=1")
            self.assertNotContains(response, "<!DOCTYPE html>")
            self.assertContains(self.client.get(self.url("list")), 'data-print="popup"')

    def test_undo_off(self):
        with mock.patch.object(QuoteLines, "undo", None):
            self.client.post(self.url("delete"), {"ids": self.pk("Door")})
            self.assertFalse(UndoStep.objects.exists())
            self.assertEqual(self.client.post(self.url("undo")).status_code, 404)
            content = self.client.get(self.url("list")).content.decode()
            self.assertIn('data-undo="off"', content)
            self.assertNotIn('data-action="undo"', content)

    def test_undo_with_another_backend(self):
        calls = []

        class Backend:
            CannotUndo = undo.CannotUndo

            def record(self, request, config, parent, parent_pks, label=""):
                calls.append(("record", label))
                return "step"

            def finish(self, step, config):
                calls.append(("finish", step))

            def discard(self, step):
                calls.append(("discard", step))

            def undo(self, request, config, parent):
                calls.append(("undo",))
                return "Delete"

            def redo(self, request, config, parent):
                raise undo.CannotUndo("Nothing to redo.")

        with mock.patch.object(QuoteLines, "undo", Backend()):
            self.client.post(self.url("delete"), {"ids": self.pk("Door")})
            self.assertContains(self.client.post(self.url("undo")), "Undone: Delete")
            self.assertEqual(self.client.post(self.url("redo")).status_code, 400)
        self.assertEqual(calls, [("record", "Delete"), ("finish", "step"), ("undo",)])
        self.assertFalse(UndoStep.objects.exists())

    def test_records_changed_signal(self):
        seen = []

        def receiver(sender, action, pks, fields, **kwargs):
            seen.append((sender, action, sorted(pks)))

        records_changed.connect(receiver)
        try:
            self.client.post(self.url("delete"), {"ids": self.pk("Door")})
            self.client.post(self.url("toggle_all"), {"collapsed": "1"})
        finally:
            records_changed.disconnect(receiver)
        actions = [action for _, action, _ in seen]
        self.assertEqual(actions[0], "delete")
        self.assertEqual(seen[0][2], [self.lines["Door"].pk])
        self.assertIn("order", actions)
        self.assertEqual(actions[-1], "collapse")
        self.assertTrue(all(sender is QuoteLines for sender, _, _ in seen))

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

    def test_media_loads_sortable_before_the_list_script(self):
        from shoveboxlist.templatetags.shoveboxlist import shoveboxlist_media
        media = shoveboxlist_media()
        self.assertLess(media.index("vendor/Sortable.min.js"), media.index("shoveboxlist/shoveboxlist.js"))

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


class Phase4Tests(TestCase):
    """Collapse/expand, undo/redo, export."""

    def setUp(self):
        self.quote = Quote.objects.create(description="Kitchen A")
        self.other = Quote.objects.create(description="Kitchen B")
        rows = [
            (0, "T", "Materials", 0, 0), (1, "N", "Base", 2, "80.00"), (1, "N", "Door", 5, "11.00"),
            (0, "T", "Labour", 0, 0), (1, "N", "Assembly", 4, "50.00"),
        ]
        self.lines = {
            text: QuoteLine.objects.create(
                quote=self.quote, position=(i + 1) * 10, level=level, recordtype=kind,
                description=text, quantity=qty, unit_price=price)
            for i, (level, kind, text, qty, price) in enumerate(rows)
        }

    def url(self, name, quote=None, **kwargs):
        kwargs["parent_pk"] = (quote or self.quote).pk
        return reverse(f"kitchen:quotelines:{name}", kwargs=kwargs)

    def outline(self, quote=None):
        lines = QuoteLine.objects.filter(quote=quote or self.quote).order_by("position")
        return [(line.level, line.description) for line in lines]

    def pk(self, text):
        return self.lines[text].pk

    # --- collapse / expand

    def test_toggle_hides_and_shows_the_branch(self):
        response = self.client.post(self.url("toggle", pk=self.pk("Materials")))
        self.assertNotContains(response, 'Base</textarea>')
        self.assertContains(response, 'aria-expanded="false"')
        response = self.client.post(self.url("toggle", pk=self.pk("Materials")))
        self.assertContains(response, 'Base</textarea>')

    def test_toggle_all(self):
        response = self.client.post(self.url("toggle_all"), {"collapsed": "1"})
        self.assertNotContains(response, 'Assembly</textarea>')
        response = self.client.post(self.url("toggle_all"), {"collapsed": "0"})
        self.assertContains(response, 'Assembly</textarea>')

    def test_insert_after_collapsed_record_goes_behind_its_branch(self):
        self.client.post(self.url("toggle", pk=self.pk("Materials")), {"collapsed": "1"})
        self.client.post(self.url("insert"), {"target": self.pk("Materials"), "place": "after"})
        self.assertEqual(self.outline()[3], (0, ""))

    # --- undo / redo

    def test_undo_and_redo_delete(self):
        self.client.post(self.url("delete"), {"ids": self.pk("Materials")})
        self.assertEqual(len(self.outline()), 4)
        response = self.client.post(self.url("undo"))
        self.assertContains(response, "Undone: Delete")
        self.assertEqual(self.outline()[0], (0, "Materials"))
        self.assertEqual(self.outline()[1], (1, "Base"))
        self.client.post(self.url("redo"))
        self.assertEqual(len(self.outline()), 4)

    def test_undo_field_edit(self):
        door = self.lines["Door"]
        self.client.post(self.url("field", pk=door.pk, field="quantity"), {"quantity": "9", "version": 0})
        self.client.post(self.url("undo"))
        door.refresh_from_db()
        self.assertEqual(door.quantity, Decimal("5"))

    def test_failed_change_leaves_no_undo_step(self):
        self.client.post(self.url("field", pk=self.pk("Door"), field="quantity"), {"quantity": "x", "version": 0})
        self.assertEqual(self.client.post(self.url("undo")).status_code, 400)

    def test_undo_refused_after_someone_else_changed_the_list(self):
        self.client.post(self.url("move"), {"ids": str(self.pk("Labour")), "target": str(self.pk("Materials")),
                                            "place": "before"})
        version = QuoteLine.objects.get(pk=self.pk("Door")).version   # the move changed it
        someone_else = Client().post(self.url("field", pk=self.pk("Door"), field="description"),
                                     {"description": "Door (changed)", "version": version})
        self.assertEqual(someone_else.status_code, 200)
        response = self.client.post(self.url("undo"))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.outline()[0], (0, "Labour"))     # nothing was thrown away

    def test_undo_cut_paste_between_quotes(self):
        self.client.post(self.url("clipboard"), {"op": "cut", "ids": str(self.pk("Labour"))})
        self.client.post(self.url("paste", self.other), {"target": ""})
        self.assertEqual(len(self.outline(self.other)), 2)
        self.client.post(self.url("undo", self.other))
        self.assertEqual(self.outline(self.other), [])
        self.assertEqual(self.outline()[-2:], [(0, "Labour"), (1, "Assembly")])

    def test_nothing_to_undo(self):
        response = self.client.post(self.url("undo"))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.content.decode(), "Nothing to undo.")

    # --- export

    def test_export_csv(self):
        response = self.client.get(self.url("export"), {"format": "csv"})
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        content = response.content.decode("utf-8-sig")
        self.assertIn("1.1;1;N;", content)
        self.assertIn("Assembly", content)

    def test_export_xlsx(self):
        try:
            import xlsxwriter  # noqa: F401
        except ImportError:
            self.skipTest("xlsxwriter not installed")
        response = self.client.get(self.url("export"))
        self.assertEqual(response.content[:2], b"PK")      # a zip: .xlsx
        self.assertIn("kitchen-a.xlsx", response["Content-Disposition"])


class SettingsAndLanguageTests(TestCase):
    """User settings (height, density, language, mode, theme) and translations."""

    def setUp(self):
        self.quote = Quote.objects.create(description="Kitchen")
        QuoteLine.objects.create(quote=self.quote, position=10, level=0, recordtype="T", description="Materials")
        QuoteLine.objects.create(quote=self.quote, position=20, level=1, recordtype="N", description="Base",
                                 quantity=2, unit_price="80.00")

    def url(self, name):
        return reverse(f"kitchen:quotelines:{name}", kwargs={"parent_pk": self.quote.pk})

    def test_settings_form(self):
        response = self.client.get(self.url("settings"))
        self.assertContains(response, "<form")
        self.assertContains(response, 'name="density"')

    def test_settings_change_the_list(self):
        response = self.client.post(self.url("settings"), {
            "height": "450px", "density": "touch", "language": "nl", "mode": "dark", "theme": "bootstrap"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("sbl:closeDialog", response["HX-Trigger"])
        content = response.content.decode()
        self.assertIn("is-touch", content)
        self.assertIn("--sbl-max-height: 450px", content)
        self.assertIn('data-sbl-theme="bootstrap"', content)
        self.assertIn('data-bs-theme="dark"', content)
        self.assertIn("Alles dichtklappen", content)          # the menu, in Dutch
        self.assertIn("Aantal", content)                      # a column title, in Dutch
        # and it sticks
        self.assertContains(self.client.get(self.url("list")), "Alles dichtklappen")

    def test_language_follows_the_environment_by_default(self):
        english = self.client.get(self.url("list"))
        self.assertContains(english, "Collapse all")
        dutch = self.client.get(self.url("list"), HTTP_ACCEPT_LANGUAGE="nl")
        self.assertContains(dutch, "Alles dichtklappen")
        self.assertContains(dutch, "Prijspost")               # record type label

    def test_read_only_users_may_change_their_settings(self):
        original = QuoteLines.can_edit
        QuoteLines.can_edit = classmethod(lambda cls, request, parent: False)
        try:
            response = self.client.post(self.url("settings"), {"density": "compact"})
            self.assertEqual(response.status_code, 200)
        finally:
            QuoteLines.can_edit = original

    def test_settings_follow_a_logged_in_user(self):
        user = User.objects.create_user("mark", password="not-used")
        first, second = Client(), Client()
        first.force_login(user)
        second.force_login(user)
        first.post(self.url("settings"), {"density": "touch"})
        self.assertContains(second.get(self.url("list")), "is-touch")

    def test_invalid_setting(self):
        response = self.client.post(self.url("settings"), {"density": "huge"})
        self.assertEqual(response.status_code, 422)


class LayoutTests(TestCase):
    def setUp(self):
        self.quote = Quote.objects.create(description="Kitchen")

    def test_columns_fold_on_narrow_lists(self):
        url = reverse("kitchen:quotelines:list", kwargs={"parent_pk": self.quote.pk})
        content = self.client.get(url).content.decode()
        self.assertIn("@container (max-width: 44rem)", content)
        self.assertIn("var(--sbl-col-article, 11ch)", content)

    def test_header_size_setting(self):
        url = reverse("kitchen:quotelines:settings", kwargs={"parent_pk": self.quote.pk})
        response = self.client.post(url, {"header_size": "large"})
        self.assertContains(response, "head-large")

    def test_full_width_setting(self):
        url = reverse("kitchen:quotelines:settings", kwargs={"parent_pk": self.quote.pk})
        self.assertContains(self.client.post(url, {"width": "full"}), "is-full")

    def test_popup_uses_a_text_area_for_the_description(self):
        line = QuoteLine.objects.create(quote=self.quote, position=10, level=0, description="Door")
        url = reverse("kitchen:quotelines:edit", kwargs={"parent_pk": self.quote.pk, "pk": line.pk})
        self.assertContains(self.client.get(url), '<textarea name="description"')

    def test_dragged_width_is_remembered(self):
        list_url = reverse("kitchen:quotelines:list", kwargs={"parent_pk": self.quote.pk})
        self.assertContains(self.client.get(list_url), "width: 1100px")       # the demo's default
        url = reverse("kitchen:quotelines:settings_width", kwargs={"parent_pk": self.quote.pk})
        self.assertEqual(self.client.post(url, {"width": "840"}).status_code, 204)
        content = self.client.get(list_url).content.decode()
        self.assertIn("is-adjustable", content)
        self.assertIn("width: 840px", content)

    def test_choosing_as_the_page_overrides_the_default(self):
        url = reverse("kitchen:quotelines:settings", kwargs={"parent_pk": self.quote.pk})
        response = self.client.post(url, {"width": ""})
        self.assertNotContains(response, "is-adjustable")

    def test_print_page_of_an_empty_list(self):
        url = reverse("kitchen:quotelines:print", kwargs={"parent_pk": self.quote.pk})
        response = self.client.get(url)
        self.assertContains(response, "<!DOCTYPE html>")
        self.assertContains(response, "window.print()")
        self.assertNotContains(response, "<tbody>")


class FormTests(TestCase):
    """The config's form is the single source: cells, autosave validation, labels, popup."""

    def setUp(self):
        self.quote = Quote.objects.create(description="Kitchen")
        self.line = QuoteLine.objects.create(quote=self.quote, position=10, level=0,
                                             description="Door", quantity=2, unit_price="10.00")

    def url(self, name, **kwargs):
        kwargs["parent_pk"] = self.quote.pk
        return reverse(f"kitchen:quotelines:{name}", kwargs=kwargs)

    def test_cells_use_the_form_widgets(self):
        content = self.client.get(self.url("list")).content.decode()
        self.assertIn('step="0.01"', content)                 # NumberInput of a DecimalField
        self.assertIn('<textarea name="description"', content)  # the form's Textarea, one row
        self.assertIn('rows="1"', content)
        self.assertIn('hx-post=', content)
        self.assertIn(">FQ</option>", content)                # show_value: codes in the list

    def test_column_titles_come_from_the_form(self):
        self.assertContains(self.client.get(self.url("list")), ">Qty<")

    def test_autosave_uses_clean_methods_of_the_form(self):
        response = self.client.post(self.url("field", pk=self.line.pk, field="quantity"),
                                    {"quantity": "-3", "version": 0})
        self.assertEqual(response.status_code, 422)
        self.assertContains(response, "cannot be negative", status_code=422)
        self.line.refresh_from_db()
        self.assertEqual(self.line.quantity, Decimal("2"))

    def test_popup_is_the_form(self):
        response = self.client.get(self.url("edit", pk=self.line.pk))
        self.assertContains(response, "Fixed quantity")       # full labels in the popup
        self.assertContains(response, 'rows="3"')


class FastWidgetTests(TestCase):
    """The fast path writes the same HTML as Django's own widget templates."""

    def setUp(self):
        self.quote = Quote.objects.create(description="Kitchen")

    def test_cells_are_identical_on_both_paths(self):
        QuoteLines.prepare()
        tricky = ['Door <b>"oak"</b> & co', "", None, "line 1\nline 2"]
        line = QuoteLine.objects.create(quote=self.quote, position=10, level=0, description="x",
                                        quantity=Decimal("2.50"), unit_price=Decimal("1234.56"))
        form = QuoteLines.editing_form()
        ids = dict(row_id="r1", cell_id="r1-N-x", base="/q/1/lines/", pk=line.pk)
        for column in QuoteLines.columns:
            if not column.editable:
                continue
            values = [column.field.value_from_object(line)]
            if column.name in ("article", "description"):
                values += tricky
            for value in values:
                with self.subTest(column=column.name, value=value):
                    fast = QuoteLines.cell_widget(form, column, value, **ids)
                    slow = QuoteLines.cell_widget(form, column, value, **ids, fast=False)
                    self.assertHTMLEqual(fast, slow)

    def test_other_widgets(self):
        from django import forms

        from shoveboxlist import fastwidgets

        class Tagged(forms.TextInput):   # a subclass: must use widget.render()
            template_name = "django/forms/widgets/text.html"

        cases = [
            (forms.CheckboxInput(), [True, False, None, ""]),
            (forms.EmailInput(attrs={"placeholder": "a@b"}), ["mark@example.com", None]),
            (forms.URLInput(), ["https://example.com/?a=1&b=<2>"]),
            (forms.NumberInput(attrs={"step": "0.01", "min": 0}), [Decimal("3.10"), 0, None]),
            (forms.Select(choices=[("", "---"), ("a", "A & B"), (1, "One")]), ["a", 1, "", None, "zz"]),
            (forms.Textarea(attrs={"rows": 3}), ["two\nlines <x>", "", None]),
        ]
        static = {"class": "sbl-input", "aria-label": "Field", "hx-swap": "none", "disabled": False}
        dynamic = {"id": "c1-in", "hx-post": "/q/1/lines/5/field/f/"}
        for widget, values in cases:
            renderer = fastwidgets.make_renderer(widget, "f", static)
            self.assertIsNotNone(renderer, widget)
            for value in values:
                with self.subTest(widget=type(widget).__name__, value=value):
                    self.assertHTMLEqual(renderer(value, dynamic),
                                         widget.render("f", value, attrs={**static, **dynamic}))
        grouped = forms.Select(choices=[("Group", [("a", "A")])])
        self.assertIsNone(fastwidgets.make_renderer(grouped, "f", static))
        self.assertIsNone(fastwidgets.make_renderer(Tagged(), "f", static))
        self.assertIsNone(fastwidgets.make_renderer(forms.DateInput(), "f", static))


class ShoveSelectionTests(TestCase):
    """Shoving a selected record moves the whole selection by as many levels."""

    def setUp(self):
        self.quote = Quote.objects.create(description="Kitchen")
        rows = [(0, "T", "Materials"), (1, "T", "Wood"), (2, "N", "Base"), (1, "T", "Metal"),
                (2, "N", "Legs"), (0, "T", "Labour")]
        self.lines = {
            text: QuoteLine.objects.create(quote=self.quote, position=(n + 1) * 10, level=level,
                                           recordtype=kind, description=text)
            for n, (level, kind, text) in enumerate(rows)
        }

    def levels(self):
        return [line.level for line in QuoteLine.objects.filter(quote=self.quote).order_by("position")]

    def shove(self, text, level, ids, **extra):
        line = self.lines[text]
        url = reverse("kitchen:quotelines:level", kwargs={"parent_pk": self.quote.pk, "pk": line.pk})
        data = {"level": level, "version": 0, "ids": ",".join(str(self.lines[t].pk) for t in ids), **extra}
        return self.client.post(url, data)

    def test_selection_moves_together_with_branches(self):
        # Wood and Metal selected, Wood shoved one level to the left: both titles and their items
        self.assertEqual(self.shove("Wood", 0, ["Wood", "Metal"]).status_code, 200)
        self.assertEqual(self.levels(), [0, 0, 1, 0, 1, 0])

    def test_without_selection_only_the_record_moves(self):
        self.shove("Wood", 0, [])
        self.assertEqual(self.levels(), [0, 0, 1, 1, 2, 0])

    def test_selection_undone_in_one_step(self):
        self.shove("Wood", 0, ["Wood", "Metal"])
        self.client.post(reverse("kitchen:quotelines:undo", kwargs={"parent_pk": self.quote.pk}))
        self.assertEqual(self.levels(), [0, 1, 2, 1, 2, 0])
