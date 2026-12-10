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

from django.db import models
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import formats

from .tree import build_tree, dotted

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
        self.subtotal = subtotal            # show the branch sum on records with children
        self.total = total                  # show the grand total in the footer
        self.field: models.Field | None = None

    def bind(self, model: type[models.Model]) -> None:
        self.field = model._meta.get_field(self.name)
        if self.label is None:
            self.label = str(self.field.verbose_name)[:1].upper() + str(self.field.verbose_name)[1:]
        numeric = isinstance(self.field, (models.DecimalField, models.IntegerField, models.FloatField))
        if self.align is None:
            self.align = "end" if numeric and not self.field.choices else "start"
        if self.decimals is None and isinstance(self.field, models.DecimalField):
            self.decimals = self.field.decimal_places

    @property
    def track(self) -> str:
        """The CSS grid track: the shrinkable column absorbs the indentation."""
        return "minmax(1.5rem, 1fr)" if self.shrinkable else self.width

    @property
    def css(self) -> str:
        classes = [f"col-{self.name}"]
        if self.shrinkable:
            classes.append("is-shrinkable")
        if self.align == "end":
            classes.append("is-end")
        return " ".join(classes)

    def visible(self, recordtype: str) -> bool:
        return self.visible_for is None or recordtype in self.visible_for

    def raw(self, item: Any) -> Any:
        return getattr(item, self.name)

    def display(self, item: Any) -> str:
        if self.field is not None and self.field.choices and not self.show_value:
            return str(getattr(item, f"get_{self.name}_display")())
        return format_value(self.raw(item), self.decimals)


class Computed(Column):
    """A value computed from the record: a model property or a function."""

    computed = True

    def __init__(self, name: str, func: Callable[[Any], Any] | None = None, **kwargs):
        kwargs.setdefault("align", "end")
        kwargs.setdefault("decimals", 2)
        super().__init__(name, **kwargs)
        self.func = func

    def bind(self, model: type[models.Model]) -> None:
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


@dataclass
class Row:
    item: Any
    pk: Any
    dom_id: str
    level: int
    recordtype: str
    type_label: str
    number: str
    has_children: bool
    collapsed: bool
    cells: list[Cell] = field(default_factory=list)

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
    max_level = 6
    types: dict[str, str] = {"N": "Item", "T": "Title", "C": "Comment"}
    number_label = "#"
    number_width = "9ch"
    indent = "1.5rem"
    numbering: Callable = staticmethod(dotted)   # f(path, item) -> str
    template_name = "shoveboxlist/widget.html"

    _bound = False

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls._bound = False
        if cls.model is not None:
            cls.name = cls.__dict__.get("name") or cls.__name__.lower()
            _registry[cls.name] = cls

    # --- setup ---------------------------------------------------------------

    @classmethod
    def prepare(cls) -> None:
        if cls._bound:
            return
        if cls.model is None or cls.parent_field is None:
            raise TypeError(f"{cls.__name__} needs both 'model' and 'parent_field'.")
        for column in cls.columns:
            column.bind(cls.model)
        cls._bound = True

    @classmethod
    def urls(cls):
        """Use as ``path("quote/<int:parent_pk>/lines/", include(QuoteLines.urls()))``."""
        from . import views

        cls.prepare()
        patterns = [path("", views.ListView.as_view(config=cls), name="list")]
        return patterns, cls.name

    # --- data ----------------------------------------------------------------

    @classmethod
    def parent_model(cls) -> type[models.Model]:
        return cls.model._meta.get_field(cls.parent_field).related_model

    @classmethod
    def get_parent(cls, request, parent_pk):
        return get_object_or_404(cls.parent_model(), pk=parent_pk)

    @classmethod
    def has_permission(cls, request, parent) -> bool:
        """Override to restrict access; called by every view."""
        return True

    @classmethod
    def get_queryset(cls, request, parent):
        return cls.model._default_manager.filter(**{cls.parent_field: parent}).order_by(
            cls.position_field, "pk"
        )

    @classmethod
    def type_of(cls, item) -> str:
        return getattr(item, cls.type_field, "") or ""

    @classmethod
    def grid_template(cls) -> str:
        return " ".join(["1.25rem", cls.number_width] + [c.track for c in cls.columns])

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
            numbering=cls.numbering,
            sums=sums,
            max_level=cls.max_level,
        )

        prefix = f"sbl-{cls.name}-{parent.pk}"
        rows = []
        for node in nodes:
            if node.hidden:
                continue
            rtype = cls.type_of(node.item)
            cells = []
            for column in cls.columns:
                if column.subtotal and node.has_children:
                    text = format_value(node.subtotals[column.name], column.decimals)
                    cells.append(Cell(column, text, True, f"{column.css} is-subtotal"))
                elif column.visible(rtype):
                    cells.append(Cell(column, column.display(node.item), True, column.css))
                else:
                    cells.append(Cell(column, "", False, f"{column.css} is-hidden"))
            rows.append(
                Row(
                    item=node.item,
                    pk=node.item.pk,
                    dom_id=f"{prefix}-r{node.item.pk}",
                    level=node.level,
                    recordtype=rtype,
                    type_label=cls.types.get(rtype, rtype),
                    number=node.number,
                    has_children=node.has_children,
                    collapsed=node.collapsed and node.has_children,
                    cells=cls.merge_hidden(cells),
                )
            )

        footer = [
            Cell(c, format_value(totals[c.name], c.decimals) if c.total else "", True, c.css)
            for c in cls.columns
        ]
        return {
            "config": cls,
            "parent": parent,
            "rows": rows,
            "columns": cls.columns,
            "footer": footer,
            "has_totals": any(c.total for c in cls.columns),
            "grid": cls.grid_template(),
            "indent": cls.indent,
            "dom_id": prefix,
            "label": cls.label or str(parent),
            "number_label": cls.number_label,
        }
