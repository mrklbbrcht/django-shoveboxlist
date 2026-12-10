import json
from dataclasses import replace

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.template.response import TemplateResponse
from django.views import View



class ShoveboxView(View):
    config = None  # set through as_view(config=...)
    http_method_names = ["get", "post"]

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.parent = self.config.get_parent(request, kwargs["parent_pk"])
        if not self.config.has_permission(request, self.parent):
            raise PermissionDenied

    def dispatch(self, request, *args, **kwargs):
        if request.method == "POST" and not self.config.can_edit(request, self.parent):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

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
            "This record was changed by someone else. The list has been reloaded.",
            status=409,
            headers={"HX-Trigger": json.dumps({"sbl:conflict": {"pk": item.pk}})},
        )

    def widget(self, status=200, headers=None):
        context = self.config.build(self.request, self.parent)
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

    def post(self, request, parent_pk, pk, field):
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
        posted = self.request.POST.get(field, "")
        error = " ".join(form.errors.get(field, [])) or " ".join(form.non_field_errors())
        for row in context["rows"]:
            if row.pk != pk:
                continue
            for cell in row.cells:
                if cell.column.name == field:
                    options = [(v, label, v == posted) for v, label, _ in cell.options]
                    cell = replace(cell, css=f"{cell.css} has-error", value=posted,
                                   options=options, error=error)
                    return {"cell": cell, "row": row}
        return None


class LevelView(ShoveboxView):
    """POST level=<n> [only=1]: shove a record (with its branch, unless only=1)."""

    def post(self, request, parent_pk, pk):
        item = self.get_item(pk)
        if conflict := self.version_conflict(item):
            return conflict
        try:
            level = int(request.POST["level"])
        except (KeyError, ValueError):
            return HttpResponseBadRequest("level must be a number")
        only = request.POST.get("only") in ("1", "true", "on")
        self.config.set_level(request, self.parent, item, level, with_children=not only)
        return self.widget()


class TypeView(ShoveboxView):
    """POST type=<key>: change the record type (fields shown and numbering change)."""

    def post(self, request, parent_pk, pk):
        item = self.get_item(pk)
        if conflict := self.version_conflict(item):
            return conflict
        recordtype = request.POST.get("type", "")
        if recordtype not in self.config.types:
            return HttpResponseBadRequest("unknown record type")
        setattr(item, self.config.type_field, recordtype)
        self.config.save_item(item, [self.config.type_field])
        return self.widget()


class EditView(ShoveboxView):
    """The popup editor (double-click a record): GET the form, POST to save."""

    template_name = "shoveboxlist/dialog.html"

    def get(self, request, parent_pk, pk):
        item = self.get_item(pk)
        return self.render_form(self.config.popup_form()(instance=item), item)

    def post(self, request, parent_pk, pk):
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
        return TemplateResponse(self.request, self.template_name, context, status=status)
