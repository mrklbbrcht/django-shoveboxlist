import json
from dataclasses import replace

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.template.response import TemplateResponse
from django.utils import translation
from django.utils.translation import gettext as _
from django.views import View

from . import export, prefs, undo
from .config import format_value



class ShoveboxView(View):
    config = None  # set through as_view(config=...)
    http_method_names = ["get", "post"]

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.parent = self.config.get_parent(request, kwargs["parent_pk"])
        if not self.config.has_permission(request, self.parent):
            raise PermissionDenied

    needs_edit = True   # POSTs need can_edit()

    def dispatch(self, request, *args, **kwargs):
        if request.method == "POST" and self.needs_edit and not self.config.can_edit(request, self.parent):
            raise PermissionDenied
        # The user's language setting for this list, else the active (environment's) language.
        language = prefs.load(request, self.config.name)["language"] or translation.get_language()
        with translation.override(language):
            response = super().dispatch(request, *args, **kwargs)
            if hasattr(response, "render") and not response.is_rendered:
                response.render()   # render now, inside the language override
        return response

    # --- helpers ---------------------------------------------------------------

    def get_item(self, pk):
        return self.config.get_item(self.request, self.parent, pk)

    def version_conflict(self, item):
        """Return a 409 response when the client's version is outdated, else None."""
        posted = self.request.POST.get("version")
        current = getattr(item, self.config.version_field, 0)
        if posted is None:
            return None
        try:
            if int(posted) == current:
                return None
        except ValueError:
            pass
        return HttpResponse(
            _("This record was changed by someone else. The list has been reloaded."),
            status=409,
            headers={"HX-Trigger": json.dumps({"sbl:conflict": {"pk": item.pk}})},
        )

    def undoable(self, label, action, parent_pks=None):
        """Run ``action`` (returns a response) with an undo snapshot taken before it."""
        backend = self.config.undo_backend()
        if backend is None:   # undo is off: the app has its own mechanism (or none)
            return action()
        step = backend.record(self.request, self.config, self.parent, parent_pks or [self.parent.pk], label)
        try:
            response = action()
        except BaseException:
            backend.discard(step)
            raise
        if response.status_code >= 400:
            backend.discard(step)
        else:
            backend.finish(step, self.config)
        return response

    def widget(self, status=200, headers=None, **extra):
        """The whole list. ``extra`` reaches the templates: focus_pk (record to focus),
        focus_column (its column to focus), select_pks (records to select), deleted (how many were deleted)."""
        context = self.config.build(self.request, self.parent)
        context.update(extra)
        response = TemplateResponse(self.request, self.config.template_name, context, status=status)
        for key, value in (headers or {}).items():
            response[key] = value
        return response


class ListView(ShoveboxView):
    """GET: the whole widget as an HTML fragment (used by htmx to refresh it)."""

    def get(self, request, *args, **kwargs):
        return self.widget()


class FieldView(ShoveboxView):
    """POST one field of one record. Autosave on ``change``.

    The edited cell itself is not swapped (the user may already be typing in
    the next one); the response only refreshes, out of band, what derives from
    it: computed cells, subtotals, totals and the record's version.
    """

    def post(self, request, *args, **kwargs):
        column = next((c for c in self.config.columns if c.name == kwargs.get("field")), None)
        label = _("Edit %(field)s") % {"field": column.label} if column else _("Edit")
        return self.undoable(label, lambda: self.change(request, *args, **kwargs))

    def change(self, request, parent_pk, pk, field):
        item = self.get_item(pk)
        if conflict := self.version_conflict(item):
            return conflict
        try:
            form_class = self.config.field_form(field)
        except LookupError:
            raise Http404(f"No editable column {field!r}")
        form = form_class(request.POST, instance=item)
        if not form.is_valid():
            context = self.config.build(request, self.parent)  # from the database, unchanged
            context["edited_pk"] = item.pk
            context["error_cell"] = self.error_cell(context, item.pk, field, form)
            return TemplateResponse(request, "shoveboxlist/oob.html", context, status=422)
        item = form.save(commit=False)
        self.config.save_item(item, [field])
        context = self.config.build(request, self.parent)
        context["edited_pk"] = item.pk
        return TemplateResponse(request, "shoveboxlist/oob.html", context)

    def error_cell(self, context, pk, field, form):
        """The edited cell again, with the rejected value and the error message."""
        error = " ".join(form.errors.get(field, [])) or " ".join(form.non_field_errors())
        for row in context["rows"]:
            if row.pk != pk:
                continue
            for cell in row.cells:
                if cell.column.name == field:
                    # the rejected input as the user typed it, in the form's own widget
                    posted = form[field].data
                    widget = self.config.cell_widget(
                        self.config.editing_form(), cell.column, posted,
                        row_id=row.dom_id, cell_id=cell.dom_id, base=context["urls"]["base"], pk=pk)
                    cell = replace(cell, css=f"{cell.css} has-error", widget=widget, error=error)
                    return {"cell": cell, "row": row}
        return None


class LevelView(ShoveboxView):
    """POST level=<n> [only=1] [ids=<pk,pk,...>]: shove a record (with its branch,
    unless only=1); the records in ids (the selection) move by as many levels."""

    def post(self, request, *args, **kwargs):
        return self.undoable(_("Shove"), lambda: self.change(request, *args, **kwargs))

    def change(self, request, parent_pk, pk):
        item = self.get_item(pk)
        if conflict := self.version_conflict(item):
            return conflict
        try:
            level = int(request.POST["level"])
        except (KeyError, ValueError):
            return HttpResponseBadRequest(_("The level must be a number."))
        only = request.POST.get("only") in ("1", "true", "on")
        together = parse_pks(request.POST.get("ids", ""))
        self.config.set_level(request, self.parent, item, level, with_children=not only,
                              together=together)
        return self.widget()


class TypeView(ShoveboxView):
    """POST type=<key>: change the record type (fields shown and numbering change)."""

    def post(self, request, *args, **kwargs):
        return self.undoable(_("Change record type"), lambda: self.change(request, *args, **kwargs))

    def change(self, request, parent_pk, pk):
        item = self.get_item(pk)
        if conflict := self.version_conflict(item):
            return conflict
        recordtype = request.POST.get("type", "")
        if recordtype not in self.config.types:
            return HttpResponseBadRequest(_("Unknown record type."))
        setattr(item, self.config.type_field, recordtype)
        self.config.save_item(item, [self.config.type_field])
        return self.widget()


class EditView(ShoveboxView):
    """The popup editor (double-click a record): GET the form, POST to save.
    The form is ShoveboxConfig.edit_form, the template ShoveboxConfig.dialog_template."""

    def get(self, request, parent_pk, pk):
        item = self.get_item(pk)
        return self.render_form(self.config.popup_form()(instance=item), item)

    def post(self, request, *args, **kwargs):
        return self.undoable(_("Edit record"), lambda: self.change(request, *args, **kwargs))

    def change(self, request, parent_pk, pk):
        item = self.get_item(pk)
        if conflict := self.version_conflict(item):
            return conflict
        form = self.config.popup_form()(request.POST, instance=item)
        if not form.is_valid():
            return self.render_form(form, item, status=422)
        item = form.save(commit=False)
        self.config.bump(item)
        item.save()
        form.save_m2m()
        dom_id = f"sbl-{self.config.name}-{self.parent.pk}"
        return self.widget(headers={
            "HX-Retarget": f"#{dom_id}",
            "HX-Reswap": "outerHTML",
            "HX-Trigger": json.dumps({"sbl:closeDialog": {}}),
        })

    def render_form(self, form, item, status=200):
        context = {
            "form": form,
            "item": item,
            "version": getattr(item, self.config.version_field, 0),
            "action": self.request.path,
            "title": str(item) or self.config.types.get(self.config.type_of(item), ""),
        }
        return TemplateResponse(self.request, self.config.dialog_template, context, status=status)


# --- structure (phase 3) ------------------------------------------------------------


def parse_pks(value: str) -> list[int]:
    pks = []
    for part in (value or "").split(","):
        part = part.strip()
        if part.isdigit():
            pks.append(int(part))
    return pks


class StructureView(ShoveboxView):
    """POSTs that change the order of the list; all answer with the whole list."""

    def target(self):
        """(target_pk, place) from POST: target=<pk or empty for the end>, place=before|after."""
        pks = parse_pks(self.request.POST.get("target", ""))
        place = self.request.POST.get("place", "after")
        return (pks[0] if pks else None), ("before" if place == "before" else "after")

    def dom_id(self):
        return f"sbl-{self.config.name}-{self.parent.pk}"

    def bad_request(self, message):
        return HttpResponseBadRequest(message, content_type="text/plain; charset=utf-8")


class InsertView(StructureView):
    def post(self, request, *args, **kwargs):
        return self.undoable(_("Insert"), lambda: self.change(request, *args, **kwargs))

    def change(self, request, parent_pk):
        target_pk, place = self.target()
        try:
            item = self.config.insert(request, self.parent, target_pk, place)
        except LookupError:
            return self.bad_request(_("That record no longer exists."))
        return self.widget(focus_pk=item.pk, focus_column=self.config.insert_focus)


class DeleteView(StructureView):
    def post(self, request, *args, **kwargs):
        return self.undoable(_("Delete"), lambda: self.change(request, *args, **kwargs))

    def change(self, request, parent_pk):
        pks = parse_pks(request.POST.get("ids", ""))
        if not pks:
            return self.bad_request(_("Nothing selected."))
        count = self.config.delete(request, self.parent, pks)
        return self.widget(deleted=count)


class MoveView(StructureView):
    def post(self, request, *args, **kwargs):
        return self.undoable(_("Move"), lambda: self.change(request, *args, **kwargs))

    def change(self, request, parent_pk):
        pks = parse_pks(request.POST.get("ids", ""))
        if not pks:
            return self.bad_request(_("Nothing selected."))
        target_pk, place = self.target()
        try:
            self.config.move(request, self.parent, pks, target_pk, place)
        except ValueError:
            return self.bad_request(_("Records cannot be moved into their own branch."))
        except LookupError:
            return self.bad_request(_("That record no longer exists."))
        return self.widget(select_pks=pks)


class ClipboardView(StructureView):
    """POST op=copy|cut, ids=...: put records (with their branches) on the clipboard."""

    def post(self, request, parent_pk):
        op = request.POST.get("op")
        if op not in ("copy", "cut"):
            return self.bad_request(_("Unknown clipboard operation."))
        pks = parse_pks(request.POST.get("ids", ""))
        if not pks:
            return self.bad_request(_("Nothing selected."))
        self.config.to_clipboard(request, self.parent, pks, op)
        return self.widget()


class PasteView(StructureView):
    def post(self, request, *args, **kwargs):
        parents = [self.parent.pk]
        clip = self.config.clipboard(request)
        if clip and clip["op"] == "cut":
            parents.append(clip["parent"])   # a cut from another list changes that one too
        return self.undoable(_("Paste"), lambda: self.change(request, *args, **kwargs), parents)

    def change(self, request, parent_pk):
        target_pk, place = self.target()
        try:
            pasted = self.config.paste(request, self.parent, target_pk, place)
        except PermissionError:
            raise PermissionDenied
        except (LookupError, ValueError) as error:
            return self.bad_request(str(error.args[0]) if error.args else _("Cannot paste here."))
        return self.widget(select_pks=pasted)


# --- phase 4 ----------------------------------------------------------------------------


class ToggleView(ShoveboxView):
    """POST [collapsed=1|0]: collapse/expand a record (toggles without the parameter)."""

    def post(self, request, parent_pk, pk):
        value = request.POST.get("collapsed")
        collapsed = None if value is None else value in ("1", "true", "on")
        self.config.toggle(request, self.parent, pk, collapsed)
        return self.widget()


class ToggleAllView(ShoveboxView):
    """POST collapsed=1|0: collapse or expand every record."""

    def post(self, request, parent_pk):
        self.config.toggle_all(request, self.parent, request.POST.get("collapsed") in ("1", "true", "on"))
        return self.widget()


class UndoView(ShoveboxView):
    redo = False

    def post(self, request, parent_pk):
        backend = self.config.undo_backend()
        if backend is None:
            raise Http404("Undo is off for this list.")
        try:
            if self.redo:
                label = backend.redo(request, self.config, self.parent)
            else:
                label = backend.undo(request, self.config, self.parent)
        except getattr(backend, "CannotUndo", undo.CannotUndo) as error:
            return HttpResponseBadRequest(str(error), content_type="text/plain; charset=utf-8")
        if self.redo:
            message = _("Redone: %(action)s") % {"action": label} if label else _("Redone")
        else:
            message = _("Undone: %(action)s") % {"action": label} if label else _("Undone")
        return self.widget(message=message)


class RedoView(UndoView):
    redo = True


class ExportView(ShoveboxView):
    """GET ?format=xlsx (default; CSV when xlsxwriter is not installed) or ?format=csv."""

    def get(self, request, parent_pk):
        if request.GET.get("format") == "csv":
            return export.csv_response(self.config, request, self.parent)
        return export.xlsx_response(self.config, request, self.parent)


class SettingsView(ShoveboxView):
    """The settings popup: height, density, language, light/dark, theme (per user)."""

    needs_edit = False   # read-only users may still set their own preferences

    def get(self, request, parent_pk):
        form = prefs.PreferencesForm(initial=self.config.stored_preferences(request))
        return self.render_form(form)

    def post(self, request, parent_pk):
        form = prefs.PreferencesForm(request.POST)
        if not form.is_valid():
            return self.render_form(form, status=422)
        prefs.save(request, self.config.name, form.cleaned_data, self.config.default_preferences)
        # Re-render in the newly chosen language.
        language = form.cleaned_data["language"] or translation.get_language()
        with translation.override(language):
            response = self.widget(headers={
                "HX-Retarget": f"#sbl-{self.config.name}-{self.parent.pk}",
                "HX-Reswap": "outerHTML",
                "HX-Trigger": json.dumps({"sbl:closeDialog": {}}),
            })
            response.render()
        return response

    def render_form(self, form, status=200):
        context = {
            "form": form,
            "action": self.request.path,
            "title": _("Settings"),
        }
        return TemplateResponse(self.request, "shoveboxlist/dialog.html", context, status=status)


class WidthView(ShoveboxView):
    """POST width=<px>: the width the user dragged the list to (204, nothing to swap)."""

    needs_edit = False

    def post(self, request, parent_pk):
        try:
            width = int(float(request.POST.get("width", "")))
        except ValueError:
            return HttpResponseBadRequest(_("The width must be a number."))
        prefs.save_width(request, self.config.name, max(200, min(width, 10000)),
                         self.config.default_preferences)
        return HttpResponse(status=204)


class PrintView(ShoveboxView):
    """GET: the print page behind "Print…" (opened in a new tab): every record,
    collapsed branches included, with the totals; the page opens the browser's print
    dialog. ?popup=1 gives ShoveboxConfig.print_popup_template instead, when set."""

    def get(self, request, parent_pk):
        config = self.config
        if request.GET.get("popup") and config.print_popup_template:
            context = {"title": _("Print"), "parent": self.parent, "config": config}
            return TemplateResponse(request, config.print_popup_template, context)
        headers, rows, totals = export.export_rows(config, request, self.parent)
        columns = config.columns
        printed = []
        for row in rows:
            cells = []
            for column, value in zip(columns, row["values"]):
                cells.append({
                    "text": format_value(value, column.decimals),
                    "css": column.css + (" is-subtotal" if column.subtotal and row["has_children"] else ""),
                })
            printed.append({**row, "cells": cells})
        footer = [{"text": format_value(totals.get(c.name), c.decimals) if c.total else "", "css": c.css}
                  for c in columns]
        context = {
            "title": config.label or str(self.parent),
            "parent": self.parent,
            "config": config,
            "number_label": config.number_label,
            "columns": columns,
            "rows": printed,
            "footer": footer if any(c.total for c in columns) else None,
            "autoprint": request.GET.get("autoprint", "1") != "0",
        }
        return TemplateResponse(request, config.print_template, context)
