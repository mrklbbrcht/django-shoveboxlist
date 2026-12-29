"""Declarative configuration of a shoveboxlist.

    class QuoteLines(ShoveboxConfig):
        model = QuoteLine
        parent_field = "quote"
        columns = [
            Column("description", shrinkable=True),
            Column("quantity", width="9ch", visible_for="N"),
            Computed("amount", width="11ch", visible_for="N", subtotal=True, total=True),
        ]

The class is never instantiated: everything is a class attribute or classmethod.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable

from django import forms
from django.db import models, transaction
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from django.conf import settings
from django.utils import formats
from django.utils.safestring import mark_safe
from django.utils.module_loading import import_string
from django.utils.text import capfirst
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from . import fastwidgets, prefs
from .signals import records_changed
from .tree import (
    branch_indices, build_tree, delete_records, dotted, fit_block, move_block, normalize_levels, shove,
    shove_many,
)

_registry: dict[str, type["ShoveboxConfig"]] = {}


def get_config(name: str) -> type["ShoveboxConfig"]:
    try:
        return _registry[name]
    except KeyError:
        raise LookupError(
            f"No shoveboxlist named {name!r}. Known: {', '.join(sorted(_registry)) or 'none'}. "
            "Make sure the module defining it is imported (e.g. from urls.py)."
        ) from None


def format_value(value: Any, decimals: int | None = None) -> str:
    if value is None:
        return ""
    if isinstance(value, (Decimal, float, int)) and not isinstance(value, bool):
        return formats.number_format(value, decimals, use_l10n=True, force_grouping=True)
    return str(value)


class Column:
    """A model field shown as a column."""

    computed = False

    def __init__(
        self,
        name: str,
        *,
        label: str | None = None,
        width: str = "10ch",
        shrinkable: bool = False,
        visible_for: str | None = None,
        align: str | None = None,
        decimals: int | None = None,
        show_value: bool = False,
        editable: bool = True,
        hide_below: str | None = None,
        subtotal: bool = False,
        total: bool = False,
    ):
        self.name = name
        self.label = label
        self.width = width
        self.shrinkable = shrinkable
        self.visible_for = visible_for      # e.g. "NT"; None = every record type
        self.align = align                  # "start" | "end"; numbers default to "end"
        self.decimals = decimals
        self.show_value = show_value        # for choice fields: show the stored value, not the label
        self.editable = editable
        self.hide_below = hide_below        # e.g. "36rem": the column folds away on narrower lists
        self.subtotal = subtotal            # show the branch sum on records with children
        self.total = total                  # show the grand total in the footer
        self.field: models.Field | None = None
        self.input_kind = "text"            # "text" | "number" | "select"

    def bind(self, model: type[models.Model], form_class: type[forms.BaseForm] | None = None) -> None:
        self.field = model._meta.get_field(self.name)
        form_field = form_class.base_fields.get(self.name) if form_class else None
        if self.label is None:
            # the form's label (Meta.labels), else the model's verbose_name; stays lazy
            self.label = form_field.label if form_field and form_field.label else capfirst(self.field.verbose_name)
        numeric = isinstance(self.field, (models.DecimalField, models.IntegerField, models.FloatField))
        if self.align is None:
            self.align = "end" if numeric and not self.field.choices else "start"
        if self.decimals is None and isinstance(self.field, models.DecimalField):
            self.decimals = self.field.decimal_places
        if self.field.choices:
            self.input_kind = "select"
        elif numeric:
            self.input_kind = "number"
        elif isinstance(self.field, models.TextField):
            self.input_kind = "textarea"   # keeps line breaks; one line high until focused
        if not self.field.editable:
            self.editable = False

    @property
    def track(self) -> str:
        """The CSS grid track: the shrinkable column absorbs the indentation.
        A column that can fold away is a variable, set to 0 on narrow lists."""
        track = "minmax(1.5rem, 1fr)" if self.shrinkable else self.width
        return f"var(--sbl-col-{self.name}, {track})" if self.hide_below else track

    @property
    def css(self) -> str:
        classes = [f"col-{self.name}"]
        if self.shrinkable:
            classes.append("is-shrinkable")
        if self.align == "end":
            classes.append("is-end")
        return " ".join(classes)

    @property
    def maxlength(self) -> int | None:
        return getattr(self.field, "max_length", None)

    @property
    def step(self) -> str:
        if isinstance(self.field, models.DecimalField):
            return "any"
        return "1"

    def visible(self, recordtype: str) -> bool:
        return self.visible_for is None or recordtype in self.visible_for

    def raw(self, item: Any) -> Any:
        return getattr(item, self.name)

    def display(self, item: Any) -> str:
        if self.field is not None and self.field.choices and not self.show_value:
            return str(getattr(item, f"get_{self.name}_display")())
        return format_value(self.raw(item), self.decimals)

    def input_value(self, item: Any) -> str:
        value = self.raw(item)
        return "" if value is None else str(value)

    def options(self, item: Any) -> list[tuple[str, str, bool]]:
        current = self.input_value(item)
        return [
            (str(value), str(value) if self.show_value else str(label), str(value) == current)
            for value, label in self.field.flatchoices
        ]


class Computed(Column):
    """A value computed from the record: a model property or a function."""

    computed = True

    def __init__(self, name: str, func: Callable[[Any], Any] | None = None, **kwargs):
        kwargs.setdefault("align", "end")
        kwargs.setdefault("decimals", 2)
        kwargs["editable"] = False
        super().__init__(name, **kwargs)
        self.func = func

    def bind(self, model: type[models.Model], form_class=None) -> None:
        if self.label is None:
            self.label = self.name.replace("_", " ").capitalize()

    def raw(self, item: Any) -> Any:
        return self.func(item) if self.func else getattr(item, self.name)


@dataclass
class Cell:
    column: Column
    text: str
    visible: bool = True
    css: str = ""
    span: int = 1            # > 1: the shrinkable cell also takes the hidden cells around it
    editable: bool = False   # render an input
    value: str = ""          # raw value for the input
    options: list = field(default_factory=list)
    dom_id: str = ""
    derived: bool = False    # computed or subtotal: refreshed out-of-band after an edit
    error: str = ""
    widget: str = ""         # the rendered input of an editable cell


@dataclass
class Row:
    item: Any
    pk: Any
    dom_id: str
    level: int
    recordtype: str
    type_label: str
    next_type: str
    number: str
    has_children: bool
    collapsed: bool
    version: int = 0
    cut: bool = False        # on the clipboard, waiting to be pasted elsewhere
    cells: list[Cell] = field(default_factory=list)
    previous_type: str = ""   # for Ctrl+↑ (the record type before this one)
    numbered: bool = True
    hidden_numbers: int = 0   # for the live preview: see tree.Node

    @property
    def aria_level(self) -> int:
        return self.level + 1


class ShoveboxConfig:
    # --- required ---
    model: type[models.Model] | None = None
    parent_field: str | None = None          # FK to the object that owns the list
    columns: list[Column] = []

    # --- optional ---
    name: str | None = None                  # registry name; default: class name in lower case
    label: str = ""                          # accessible name of the treegrid
    level_field = "level"
    position_field = "position"
    type_field = "recordtype"
    collapsed_field = "collapsed"
    version_field = "version"
    max_level = 6
    types: dict[str, str] = {"N": gettext_lazy("Item"), "T": gettext_lazy("Title"), "C": gettext_lazy("Comment")}
    number_label = "#"
    number_width = "9ch"
    indent = "1.5rem"
    numbering: Callable = staticmethod(dotted)   # f(path, item) -> str
    unnumbered_types = "C"                   # no number, not counted; "" = number every record type
    # The single source for editing: its widgets render the cells, its fields and
    # clean_<field>() methods validate the autosave, and it is the popup editor (with
    # a crispy FormHelper if you like). Default: generated from the editable columns.
    form: type[forms.ModelForm] | None = None
    edit_form: type[forms.ModelForm] | None = None  # another form for the popup only (default: form)
    # The column that gets the focus in a record just inserted, e.g. "description".
    # None, or not editable in that record: its first field.
    insert_focus: str | None = None
    template_name = "shoveboxlist/widget.html"
    dialog_template = "shoveboxlist/dialog.html"
    # "Print…": a print page in a new tab (every record, totals, the browser's print
    # dialog). Set print_popup_template to show a popup of yours first (see README).
    print_template = "shoveboxlist/print.html"
    print_popup_template: str | None = None
    # Undo/redo: "snapshot" (built in, the table UndoStep), None (off: the app has its
    # own mechanism), or an object / dotted path with record, finish, discard, undo, redo
    # and CannotUndo, like shoveboxlist.undo (see README "Undo").
    undo: Any = "snapshot"

    _bound = False

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls._bound = False
        if cls.model is not None:
            cls.name = cls.__dict__.get("name") or cls.__name__.lower()
            _registry[cls.name] = cls

    @classmethod
    def number_prefix(cls, request, parent) -> str:
        """Override: what every number of this list starts with, e.g. ``f"{parent.reference}."``
        for 143A.1, 143A.1.1, … Unlike a ``numbering`` of your own it keeps the live preview."""
        return ""

    @classmethod
    def numbering_for(cls, request, parent) -> Callable:
        """``numbering`` with the prefix of this list."""
        prefix = cls.number_prefix(request, parent)
        if not prefix:
            return cls.numbering
        return lambda path, item: f"{prefix}{cls.numbering(path, item)}"

    # --- setup ---------------------------------------------------------------

    @classmethod
    def prepare(cls) -> None:
        if cls._bound:
            return
        if cls.model is None or cls.parent_field is None:
            raise TypeError(f"{cls.__name__} needs both 'model' and 'parent_field'.")
        if cls.insert_focus and cls.insert_focus not in {c.name for c in cls.columns}:
            raise ValueError(f"{cls.__name__}.insert_focus: there is no column {cls.insert_focus!r}.")
        cls._row_form = None
        form_class = cls.form
        for column in cls.columns:
            column.bind(cls.model, form_class)
            if form_class is not None and column.editable and column.name not in form_class.base_fields:
                column.editable = False      # not in the form: shown, not edited
        cls._bound = True

    @classmethod
    def urls(cls):
        """Use as ``path("quote/<int:parent_pk>/lines/", include(QuoteLines.urls()))``."""
        from . import views

        cls.prepare()
        patterns = [
            path("", views.ListView.as_view(config=cls), name="list"),
            path("<int:pk>/field/<str:field>/", views.FieldView.as_view(config=cls), name="field"),
            path("<int:pk>/level/", views.LevelView.as_view(config=cls), name="level"),
            path("<int:pk>/type/", views.TypeView.as_view(config=cls), name="type"),
            path("<int:pk>/edit/", views.EditView.as_view(config=cls), name="edit"),
            path("insert/", views.InsertView.as_view(config=cls), name="insert"),
            path("delete/", views.DeleteView.as_view(config=cls), name="delete"),
            path("move/", views.MoveView.as_view(config=cls), name="move"),
            path("clipboard/", views.ClipboardView.as_view(config=cls), name="clipboard"),
            path("paste/", views.PasteView.as_view(config=cls), name="paste"),
            path("<int:pk>/toggle/", views.ToggleView.as_view(config=cls), name="toggle"),
            path("toggle-all/", views.ToggleAllView.as_view(config=cls), name="toggle_all"),
            path("undo/", views.UndoView.as_view(config=cls), name="undo"),
            path("redo/", views.RedoView.as_view(config=cls), name="redo"),
            path("export/", views.ExportView.as_view(config=cls), name="export"),
            path("settings/", views.SettingsView.as_view(config=cls), name="settings"),
            path("settings/width/", views.WidthView.as_view(config=cls), name="settings_width"),
            path("print/", views.PrintView.as_view(config=cls), name="print"),
        ]
        return patterns, cls.name

    # Set this when the urls are included inside another namespace,
    # e.g. "kitchen:quotelines". Default: the registry name.
    url_namespace: str = ""

    @classmethod
    def namespace(cls) -> str:
        return cls.url_namespace or cls.name

    # --- permissions -----------------------------------------------------------

    @classmethod
    def has_permission(cls, request, parent) -> bool:
        """Override to restrict viewing; called by every view."""
        return True

    @classmethod
    def can_edit(cls, request, parent) -> bool:
        """Override to make the list read-only for some users."""
        return True

    # --- data ----------------------------------------------------------------

    @classmethod
    def parent_model(cls) -> type[models.Model]:
        return cls.model._meta.get_field(cls.parent_field).related_model

    @classmethod
    def get_parent(cls, request, parent_pk):
        return get_object_or_404(cls.parent_model(), pk=parent_pk)

    @classmethod
    def get_queryset(cls, request, parent):
        return cls.model._default_manager.filter(**{cls.parent_field: parent}).order_by(
            cls.position_field, "pk"
        )

    @classmethod
    def get_item(cls, request, parent, pk):
        return get_object_or_404(cls.get_queryset(request, parent), pk=pk)

    @classmethod
    def type_of(cls, item) -> str:
        return getattr(item, cls.type_field, "") or ""

    @classmethod
    def is_numbered(cls, item) -> bool:
        recordtype = cls.type_of(item)
        return not recordtype or recordtype not in cls.unnumbered_types

    @classmethod
    def next_type(cls, recordtype: str) -> str:
        keys = list(cls.types)
        if recordtype not in keys:
            return keys[0]
        return keys[(keys.index(recordtype) + 1) % len(keys)]

    @classmethod
    def previous_type(cls, recordtype: str) -> str:
        keys = list(cls.types)
        if recordtype not in keys:
            return keys[-1]
        return keys[(keys.index(recordtype) - 1) % len(keys)]

    @classmethod
    def undo_backend(cls):
        """The undo mechanism of this list, or None when undo is off."""
        value = cls.undo
        if value == "snapshot":
            from . import undo
            return undo
        if not value:
            return None
        return import_string(value) if isinstance(value, str) else value

    @classmethod
    def editable_columns(cls) -> list[Column]:
        cls.prepare()
        return [c for c in cls.columns if c.editable]

    _row_form = None

    @classmethod
    def row_form(cls) -> type[forms.ModelForm]:
        """The form behind the cells: ``form``, else one generated from the editable columns."""
        cls.prepare()
        if cls.form is not None:
            return cls.form
        if cls._row_form is None:
            names = [c.name for c in cls.columns if c.editable]
            cls._row_form = forms.modelform_factory(cls.model, fields=names)
        return cls._row_form

    @classmethod
    def field_form(cls, name: str) -> type[forms.ModelForm]:
        """A form for one field, derived from row_form(): it keeps that form's widgets,
        field definitions and clean_<field>() method; clean() sees only this field."""
        if name not in {c.name for c in cls.editable_columns()}:
            raise LookupError(name)
        return forms.modelform_factory(cls.model, form=cls.row_form(), fields=[name])

    @staticmethod
    def _cell_attrs(widget, column) -> dict:
        """Attributes every cell of this column gets, whatever the record."""
        classes = [widget.attrs.get("class", ""), "sbl-input"]
        attrs = {
            "aria-label": str(column.label),
            "autocomplete": "off",
            "hx-trigger": "change",
            "hx-swap": "none",
        }
        if isinstance(widget, forms.Textarea):
            attrs["rows"] = 1                      # one line in the list (see "long texts")
            classes.append("sbl-textarea")
        if getattr(widget, "input_type", None) == "checkbox":
            classes.append("sbl-checkbox")
        attrs["class"] = " ".join(c for c in classes if c)
        return attrs

    @staticmethod
    def _record_attrs(column, *, row_id: str, cell_id: str, base: str, pk) -> dict:
        """Attributes that differ per record."""
        return {
            "id": f"{cell_id}-in",
            "hx-post": f"{base}{pk}/field/{column.name}/",
            "hx-include": f"#{row_id}-v",
        }

    @classmethod
    def cell_widget(cls, form, column, value, *, row_id: str, cell_id: str, base: str, pk,
                    fast: bool = True) -> str:
        """The input of one cell: the form field's own widget, with the attributes the
        list needs (id, label, class, htmx autosave). Standard widgets take the fast
        path (fastwidgets.py, same HTML), others widget.render()."""
        field = form.fields[column.name]
        widget = field.widget
        prepared = field.prepare_value(value)
        record = cls._record_attrs(column, row_id=row_id, cell_id=cell_id, base=base, pk=pk)
        renderers = getattr(form, "_sbl_fast", None)
        if renderers is None:
            renderers = form._sbl_fast = {}
        if fast:
            if column.name not in renderers:
                renderers[column.name] = fastwidgets.make_renderer(
                    widget, column.name, cls._cell_attrs(widget, column))
            renderer = renderers[column.name]
            if renderer is not None:
                return mark_safe(renderer(prepared, record))
        attrs = {**cls._cell_attrs(widget, column), **record}
        return mark_safe(widget.render(column.name, prepared, attrs=attrs, renderer=form.renderer))

    @classmethod
    def editing_form(cls):
        """One unbound row form for rendering a whole list. Choices of foreign keys are
        read once here, not once per record."""
        form = cls.row_form()()
        for field in form.fields.values():
            if isinstance(field, forms.ModelChoiceField):
                field.widget.choices = list(field.choices)
        for column in cls.columns:
            # show_value: the list shows the stored codes (narrow column), the popup the labels
            field = form.fields.get(column.name)
            if column.show_value and field is not None and hasattr(field.widget, "choices"):
                field.widget.choices = [(value, value if value != "" else label)
                                        for value, label in field.widget.choices]
        return form

    @classmethod
    def popup_form(cls) -> type[forms.ModelForm]:
        """The popup editor's form: edit_form, else form, else the record type plus the
        editable columns, with a resizable text area for the shrinkable column and long texts."""
        if cls.edit_form is not None:
            return cls.edit_form
        if cls.form is not None:
            return cls.form
        columns = cls.editable_columns()
        names = [cls.type_field] + [c.name for c in columns]
        widgets = {
            c.name: forms.Textarea(attrs={"rows": 3})
            for c in columns
            if isinstance(c.field, (models.CharField, models.TextField)) and not c.field.choices
            and (c.shrinkable or isinstance(c.field, models.TextField) or (c.field.max_length or 0) >= 80)
        }
        return forms.modelform_factory(cls.model, fields=names, widgets=widgets)

    # --- writes ----------------------------------------------------------------

    @classmethod
    def bump(cls, item) -> None:
        setattr(item, cls.version_field, getattr(item, cls.version_field, 0) + 1)

    @classmethod
    def save_item(cls, item, fields: list[str]) -> None:
        cls.bump(item)
        item.save(update_fields=[*fields, cls.version_field])

    @classmethod
    def set_level(cls, request, parent, item, level: int, with_children: bool = True,
                  together=None) -> None:
        """Shove ``item`` to ``level`` and store every level that changed.

        ``together``: pks of other records (the selection) that move by the same
        number of levels as ``item``."""
        with transaction.atomic():
            items = list(cls.get_queryset(request, parent).select_for_update())
            levels = [getattr(i, cls.level_field) for i in items]
            index = next(n for n, i in enumerate(items) if i.pk == item.pk)
            others = {pk for pk in (together or []) if pk != item.pk}
            if others:
                indices = [n for n, i in enumerate(items) if i.pk in others or n == index]
                new_levels = shove_many(levels, indices, level - levels[index],
                                        with_children=with_children, max_level=cls.max_level)
            else:
                new_levels = shove(levels, index, level, with_children=with_children,
                                   max_level=cls.max_level)
            cls._store_levels(items, new_levels)

    @classmethod
    def repair_levels(cls, request, parent) -> None:
        """Make stored levels obey the level rule (after imports or manual edits)."""
        with transaction.atomic():
            items = list(cls.get_queryset(request, parent).select_for_update())
            levels = [getattr(i, cls.level_field) for i in items]
            cls._store_levels(items, normalize_levels(levels, cls.max_level))

    # --- structure: insert, delete, move, clipboard ------------------------------

    CLIPBOARD_KEY = "shoveboxlist_clipboard"

    @classmethod
    def _locked(cls, request, parent) -> list:
        return list(cls.get_queryset(request, parent).select_for_update())

    @classmethod
    def _apply_order(cls, items, levels) -> None:
        """Store positions 10, 20, 30 ... and the levels of ``items`` in this order."""
        changed = []
        for n, (item, level) in enumerate(zip(items, normalize_levels(levels, cls.max_level))):
            position = (n + 1) * 10
            if getattr(item, cls.position_field) != position or getattr(item, cls.level_field) != level:
                setattr(item, cls.position_field, position)
                setattr(item, cls.level_field, level)
                cls.bump(item)
                changed.append(item)
        if changed:
            fields = [cls.position_field, cls.level_field, cls.version_field]
            cls.model._default_manager.bulk_update(changed, fields)
            records_changed.send(sender=cls, action="order", pks=[i.pk for i in changed], fields=fields)

    @classmethod
    def _gap(cls, items, target_pk, place) -> int:
        """Index in ``items`` where something placed before/after ``target_pk`` goes."""
        if target_pk is None:
            return len(items)
        index = next((n for n, i in enumerate(items) if i.pk == target_pk), None)
        if index is None:
            raise LookupError(_("That record no longer exists."))
        return index + (1 if place == "after" else 0)

    @classmethod
    def new_item(cls, request, parent):
        """Override to give new records other defaults."""
        return cls.model(**{cls.parent_field: parent})

    @classmethod
    def insert(cls, request, parent, target_pk=None, place="after"):
        """A new record right before/after ``target_pk`` (default: at the end)."""
        with transaction.atomic():
            items = cls._locked(request, parent)
            levels = [getattr(i, cls.level_field) for i in items]
            gap = cls._gap(items, target_pk, place)
            if target_pk is None:
                reference = levels[-1] if levels else 0
            elif place == "after":
                target = gap - 1
                reference = levels[target]
                if getattr(items[target], cls.collapsed_field, False):
                    # after a collapsed record: behind its hidden branch, not inside it
                    while gap < len(levels) and levels[gap] > reference:
                        gap += 1
            else:
                reference = levels[gap]
            previous = levels[gap - 1] if gap > 0 else None
            following = levels[gap] if gap < len(levels) else None
            level = fit_block(previous, following, [reference])[0]
            item = cls.new_item(request, parent)
            setattr(item, cls.level_field, level)
            setattr(item, cls.position_field, 0)
            item.save()
            items.insert(gap, item)
            levels.insert(gap, level)
            cls._apply_order(items, levels)
        return item

    @classmethod
    def delete(cls, request, parent, pks) -> int:
        """Delete the records (not their branches: children move up where needed)."""
        with transaction.atomic():
            items = cls._locked(request, parent)
            wanted = set(pks)
            doomed = [n for n, i in enumerate(items) if i.pk in wanted]
            if not doomed:
                return 0
            levels = [getattr(i, cls.level_field) for i in items]
            kept, new_levels = delete_records(levels, doomed)
            doomed_pks = [items[n].pk for n in doomed]
            cls.model._default_manager.filter(pk__in=doomed_pks).delete()
            records_changed.send(sender=cls, action="delete", pks=doomed_pks, fields=[])
            cls._apply_order([items[n] for n in kept], new_levels)
        return len(doomed)

    @classmethod
    def move(cls, request, parent, pks, target_pk=None, place="after") -> None:
        """Move records with their branches before/after ``target_pk``."""
        with transaction.atomic():
            items = cls._locked(request, parent)
            index = {i.pk: n for n, i in enumerate(items)}
            moved = [index[pk] for pk in pks if pk in index]
            if not moved:
                return
            target = index.get(target_pk) if target_pk is not None else None
            if target_pk is not None and target is None:
                raise LookupError(target_pk)
            levels = [getattr(i, cls.level_field) for i in items]
            collapsed = [n for n, i in enumerate(items) if getattr(i, cls.collapsed_field, False)]
            order, new_levels = move_block(levels, moved, target, place, cls.max_level, collapsed)
            cls._apply_order([items[n] for n in order], new_levels)

    @classmethod
    def with_branches(cls, request, parent, pks) -> list:
        items = list(cls.get_queryset(request, parent))
        index = {i.pk: n for n, i in enumerate(items)}
        levels = [getattr(i, cls.level_field) for i in items]
        chosen = branch_indices(levels, [index[pk] for pk in pks if pk in index])
        return [items[n].pk for n in chosen]

    @classmethod
    def toggle(cls, request, parent, pk, collapsed: bool | None = None) -> None:
        """Collapse or expand one record (a view setting: no version change, no undo)."""
        item = cls.get_item(request, parent, pk)
        value = not getattr(item, cls.collapsed_field) if collapsed is None else collapsed
        cls.get_queryset(request, parent).filter(pk=item.pk).update(**{cls.collapsed_field: value})
        records_changed.send(sender=cls, action="collapse", pks=[item.pk], fields=[cls.collapsed_field])

    @classmethod
    def toggle_all(cls, request, parent, collapsed: bool) -> None:
        records = cls.get_queryset(request, parent)
        pks = list(records.values_list("pk", flat=True))
        records.update(**{cls.collapsed_field: collapsed})
        records_changed.send(sender=cls, action="collapse", pks=pks, fields=[cls.collapsed_field])

    # The clipboard: per logged-in user in the database (shared by all their browsers),
    # else in the session.

    @staticmethod
    def _user(request):
        user = getattr(request, "user", None)
        return user if user is not None and user.is_authenticated else None

    @classmethod
    def clipboard(cls, request) -> dict | None:
        if request is None:
            return None
        if user := cls._user(request):
            from .models import Clipboard

            row = Clipboard.objects.filter(user=user, list=cls.name).first()
            data = row.data if row else None
        else:
            data = getattr(request, "session", {}).get(cls.CLIPBOARD_KEY)
        return data if data and data.get("list") == cls.name else None

    @classmethod
    def to_clipboard(cls, request, parent, pks, op: str) -> int:
        pks = cls.with_branches(request, parent, pks)
        data = {"list": cls.name, "op": op, "parent": parent.pk, "pks": pks}
        if user := cls._user(request):
            from .models import Clipboard

            Clipboard.objects.update_or_create(user=user, list=cls.name, defaults={"data": data})
        else:
            request.session[cls.CLIPBOARD_KEY] = data
        return len(pks)

    @classmethod
    def clear_clipboard(cls, request) -> None:
        if user := cls._user(request):
            from .models import Clipboard

            Clipboard.objects.filter(user=user, list=cls.name).delete()
        else:
            request.session.pop(cls.CLIPBOARD_KEY, None)

    @classmethod
    def copy_item(cls, item, parent):
        """A copy of ``item`` for ``parent``. Override to copy related objects too."""
        item.pk = None
        item._state.adding = True
        setattr(item, cls.parent_field, parent)
        setattr(item, cls.version_field, 0)
        return item

    @classmethod
    def paste(cls, request, parent, target_pk=None, place="after") -> list:
        """Paste the clipboard before/after ``target_pk``. Returns the pasted pks.

        Copy: new records. Cut: the records move (also from another list of the
        same kind, e.g. another quote) and the clipboard is emptied.
        """
        clip = cls.clipboard(request)
        if not clip:
            raise LookupError(_("The clipboard is empty."))
        source_parent = cls.get_parent(request, clip["parent"])
        if not cls.has_permission(request, source_parent):
            raise PermissionError
        cut = clip["op"] == "cut"
        if cut and not cls.can_edit(request, source_parent):
            raise PermissionError
        with transaction.atomic():
            sources = list(cls.get_queryset(request, source_parent).filter(pk__in=clip["pks"]))
            if not sources:
                cls.clear_clipboard(request)
                raise LookupError(_("The records on the clipboard no longer exist."))
            if cut and target_pk in {s.pk for s in sources}:
                raise ValueError(_("Cannot paste records into themselves."))
            same_list = source_parent.pk == parent.pk
            if cut and same_list:
                cls.move(request, parent, [s.pk for s in sources], target_pk, place)
                pasted = [s.pk for s in sources]
            else:
                block = [getattr(s, cls.level_field) for s in sources]
                if cut:
                    for s in sources:
                        setattr(s, cls.parent_field, parent)
                        cls.bump(s)
                        s.save()
                    new = sources
                else:
                    new = []
                    for s in sources:
                        copy = cls.copy_item(s, parent)
                        copy.save()
                        new.append(copy)
                items = [i for i in cls._locked(request, parent) if i.pk not in {n.pk for n in new}]
                levels = [getattr(i, cls.level_field) for i in items]
                gap = cls._gap(items, target_pk, place)
                previous = levels[gap - 1] if gap > 0 else None
                following = levels[gap] if gap < len(levels) else None
                block = fit_block(previous, following, block)
                cls._apply_order(items[:gap] + new + items[gap:], levels[:gap] + block + levels[gap:])
                if cut:  # close the hole in the list they came from
                    rest = cls._locked(request, source_parent)
                    cls._apply_order(rest, [getattr(i, cls.level_field) for i in rest])
                pasted = [n.pk for n in new]
        if cut:
            cls.clear_clipboard(request)
        return pasted

    @classmethod
    def _store_levels(cls, items, new_levels) -> None:
        changed = []
        for item, new in zip(items, new_levels):
            if getattr(item, cls.level_field) != new:
                setattr(item, cls.level_field, new)
                cls.bump(item)
                changed.append(item)
        if changed:
            fields = [cls.level_field, cls.version_field]
            cls.model._default_manager.bulk_update(changed, fields)
            records_changed.send(sender=cls, action="level", pks=[i.pk for i in changed], fields=fields)

    # --- rendering -------------------------------------------------------------

    @classmethod
    def environment_theme(cls, request) -> str:
        """The theme when the user chose "as the environment": SHOVEBOXLIST_THEME.
        Override to decide per request (e.g. by the theme of the surrounding page)."""
        return getattr(settings, "SHOVEBOXLIST_THEME", "")

    # Settings a user starts with, until they save their own, e.g. {"width": "custom",
    # "custom_width": "1100", "density": "compact"} (keys: see prefs.FIELDS).
    default_preferences: dict = {}

    @classmethod
    def stored_preferences(cls, request) -> dict:
        return prefs.load(request, cls.name, cls.default_preferences)

    @classmethod
    def preferences(cls, request) -> dict:
        """The user's settings (see prefs.py), with the environment's defaults filled in."""
        p = cls.stored_preferences(request)
        theme = p["theme"] or cls.environment_theme(request)
        p["theme"] = "" if theme == "builtin" else theme
        return p

    @staticmethod
    def client_messages() -> dict:
        """Texts the script shows, translated here. {n} and {status} are filled in there."""
        return {
            "deleted": _("{n} record(s) deleted."),
            "undo": _("Undo"),
            "confirmDeleteOne": _("Delete this record? What is under it moves up one level."),
            "confirmDeleteMany": _("Delete these {n} records? What is under them moves up one level."),
            "copied": _("Copied: {n} record(s) with what is under them. Paste with Ctrl+V or the menu."),
            "cut": _("Cut: {n} record(s) with what is under them. Paste with Ctrl+V or the menu."),
            "conflict": _("Changed by someone else. The list has been reloaded."),
            "couldNotSave": _("Could not save ({status})."),
            "noConnection": _("No connection: the change was not saved."),
        }

    @classmethod
    def grid_template(cls, number_prefix="") -> str:
        number = f"var(--sbl-num-w, {cls.number_width})"
        if number_prefix:      # number_width is the room for the number itself
            number = f"calc({number} + {len(number_prefix)}ch)"
        return " ".join(["var(--sbl-grip-w)", "var(--sbl-type-w)", number]
                        + [c.track for c in cls.columns])

    @staticmethod
    def merge_hidden(cells: list[Cell]) -> list[Cell]:
        """Let the shrinkable cell take over the hidden cells around it, so a
        title or comment gets all the room its record type leaves free."""
        merged: list[Cell] = []
        i = 0
        while i < len(cells):
            cell = cells[i]
            j = i + 1
            if cell.visible and cell.column.shrinkable:
                while merged and not merged[-1].visible:
                    merged.pop()
                    cell.span += 1
                while j < len(cells) and not cells[j].visible:
                    j += 1
                    cell.span += 1
            merged.append(cell)
            i = j
        return merged

    @classmethod
    def build(cls, request, parent) -> dict:
        """Everything the templates need, computed in one pass over the list."""
        cls.prepare()
        editing = cls.can_edit(request, parent)
        items = list(cls.get_queryset(request, parent))
        summed = [c for c in cls.columns if c.subtotal or c.total]
        sums = {
            c.name: (lambda item, c=c: c.raw(item) if c.visible(cls.type_of(item)) else None)
            for c in summed
        }
        nodes, totals = build_tree(
            items,
            level_of=lambda item: getattr(item, cls.level_field),
            collapsed_of=lambda item: getattr(item, cls.collapsed_field, False),
            numbering=cls.numbering_for(request, parent),
            numbered=cls.is_numbered,
            sums=sums,
            max_level=cls.max_level,
        )

        prefix = f"sbl-{cls.name}-{parent.pk}"
        number_prefix = cls.number_prefix(request, parent)
        base_url = reverse(f"{cls.namespace()}:list", kwargs={"parent_pk": parent.pk})
        form = cls.editing_form() if editing else None
        clip = cls.clipboard(request)
        cut_pks = set(clip["pks"]) if clip and clip["op"] == "cut" else set()
        rows = []
        for node in nodes:
            if node.hidden:
                continue
            item = node.item
            rtype = cls.type_of(item)
            row_id = f"{prefix}-r{item.pk}"
            cells = []
            for column in cls.columns:
                # The record type is part of the id: htmx's settle step copies the old
                # class/style onto elements with the same id, so a comment's wide
                # description cell would briefly keep its span after a type change.
                cell_id = f"{row_id}-{rtype}-{column.name}"
                if column.subtotal and node.has_children:
                    text = format_value(node.subtotals[column.name], column.decimals)
                    cells.append(Cell(column, text, True, f"{column.css} is-subtotal",
                                      dom_id=cell_id, derived=True))
                elif column.visible(rtype):
                    cell = Cell(column, column.display(item), True, column.css,
                                dom_id=cell_id, derived=column.computed)
                    if editing and column.editable:
                        cell.editable = True
                        cell.widget = cls.cell_widget(
                            form, column, column.field.value_from_object(item),
                            row_id=row_id, cell_id=cell_id, base=base_url, pk=item.pk)
                    cells.append(cell)
                else:
                    cells.append(Cell(column, "", False, f"{column.css} is-hidden", dom_id=cell_id))
            rows.append(
                Row(
                    item=item,
                    pk=item.pk,
                    dom_id=row_id,
                    level=node.level,
                    recordtype=rtype,
                    type_label=cls.types.get(rtype, rtype),
                    next_type=cls.next_type(rtype),
                    previous_type=cls.previous_type(rtype),
                    number=node.number,
                    numbered=node.numbered,
                    hidden_numbers=node.hidden_numbers,
                    has_children=node.has_children,
                    collapsed=node.collapsed and node.has_children,
                    version=getattr(item, cls.version_field, 0),
                    cut=item.pk in cut_pks,
                    cells=cls.merge_hidden(cells),
                )
            )

        footer = [
            Cell(c, format_value(totals[c.name], c.decimals) if c.total else "", True, c.css,
                 dom_id=f"{prefix}-total-{c.name}", derived=c.total)
            for c in cls.columns
        ]
        ns = cls.namespace()
        return {
            "config": cls,
            "parent": parent,
            "rows": rows,
            "columns": cls.columns,
            "footer": footer,
            "has_totals": any(c.total for c in cls.columns),
            "grid": cls.grid_template(number_prefix),
            "number_prefix": number_prefix,
            "indent": cls.indent,
            "max_level": cls.max_level,
            "dom_id": prefix,
            "label": cls.label or str(parent),
            "number_label": cls.number_label,
            "editing": editing,
            "clipboard": clip,
            # the script can preview the default numbering live while shoving
            "live_numbering": cls.numbering is dotted,
            "client_messages": cls.client_messages(),
            "undo_enabled": cls.undo_backend() is not None,
            "print_popup": bool(cls.print_popup_template),
            "folding": [c for c in cls.columns if c.hide_below],
            "prefs": cls.preferences(request),
            "messages_id": f"{prefix}-messages",
            "urls": {
                "list": reverse(f"{ns}:list", kwargs={"parent_pk": parent.pk}),
                # templates append "<pk>/field/<name>/" etc. to this base
                "base": reverse(f"{ns}:list", kwargs={"parent_pk": parent.pk}),
            },
        }
