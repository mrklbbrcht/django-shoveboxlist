"""Export a shoveboxlist to Excel (with outline grouping per level) or CSV."""

import csv
import io
import re
from decimal import Decimal

from django.http import HttpResponse
from django.utils.text import slugify

from .tree import build_tree

try:
    import xlsxwriter
except ImportError:  # pragma: no cover - optional dependency
    xlsxwriter = None


def export_rows(config, request, parent):
    """All records (collapsed branches included) as plain values.

    Returns (headers, rows, totals); every row is a dict with number, level,
    recordtype and values (one per column: Decimal, str or None).
    """
    config.prepare()
    items = list(config.get_queryset(request, parent))
    summed = [c for c in config.columns if c.subtotal or c.total]
    sums = {
        c.name: (lambda item, c=c: c.raw(item) if c.visible(config.type_of(item)) else None)
        for c in summed
    }
    nodes, totals = build_tree(
        items,
        level_of=lambda item: getattr(item, config.level_field),
        numbering=config.numbering_for(request, parent),
        numbered=config.is_numbered,
        sums=sums,
        max_level=config.max_level,
    )
    rows = []
    for node in nodes:
        rtype = config.type_of(node.item)
        values = []
        for column in config.columns:
            if column.subtotal and node.has_children:
                values.append(node.subtotals[column.name])
            elif not column.visible(rtype):
                values.append(None)
            elif column.field is not None and column.field.choices and not column.show_value:
                values.append(column.display(node.item))
            else:
                value = column.raw(node.item)
                values.append(value if isinstance(value, (Decimal, int, float)) and not isinstance(value, bool)
                              else ("" if value is None else str(value)))
        rows.append({
            "number": node.number, "level": node.level, "recordtype": rtype,
            "has_children": node.has_children, "values": values,
        })
    headers = [config.number_label] + [str(c.label) for c in config.columns]
    return headers, rows, totals


def _filename(parent, extension):
    return f"{slugify(str(parent)) or 'list'}.{extension}"


def csv_response(config, request, parent):
    headers, rows, totals = export_rows(config, request, parent)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(headers[:1] + ["Level", "Type"] + headers[1:])
    for row in rows:
        writer.writerow(
            [row["number"], row["level"], row["recordtype"]]
            + ["" if v is None else v for v in row["values"]]
        )
    if any(c.total for c in config.columns):
        writer.writerow(["", "", ""] + [totals[c.name] if c.total else "" for c in config.columns])
    response = HttpResponse("﻿" + buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{_filename(parent, "csv")}"'
    return response


def _width(column) -> int:
    if column.shrinkable:
        return 50
    match = re.match(r"([\d.]+)ch", column.width or "")
    return int(float(match.group(1))) + 2 if match else 12


def xlsx_response(config, request, parent):
    if xlsxwriter is None:
        return csv_response(config, request, parent)
    headers, rows, totals = export_rows(config, request, parent)
    buffer = io.BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True})
    sheet = book.add_worksheet(re.sub(r"[\[\]:*?/\\]", " ", str(parent))[:31] or "List")

    formats = {}

    def fmt(kind="N", level=0, decimals=None, bold=False, indent=False):
        key = (kind, level if indent else 0, decimals, bold)
        if key not in formats:
            spec = {"valign": "vcenter"}
            if kind == "T":
                spec.update(bold=True, bg_color="#CFE0D2")   # rgb(207, 224, 210), the ledger green
            elif kind == "C":
                spec.update(italic=True, font_color="#9B2C1F")
            if bold:
                spec["bold"] = True
            if indent and level:
                spec["indent"] = level
            if decimals is not None:
                spec["num_format"] = "#,##0" + ("." + "0" * decimals if decimals else "")
            formats[key] = book.add_format(spec)
        return formats[key]

    header = book.add_format({"bold": True, "bottom": 1, "bg_color": "#F2F2F2"})
    sheet.write_row(0, 0, headers, header)
    sheet.freeze_panes(1, 0)
    sheet.set_column(0, 0, max([12] + [len(row["number"]) + 1 for row in rows]))
    for n, column in enumerate(config.columns, start=1):
        sheet.set_column(n, n, _width(column))
    sheet.outline_settings(True, False, True, False)   # +/- buttons above the groups

    for r, row in enumerate(rows, start=1):
        kind = row["recordtype"]
        sheet.write_string(r, 0, row["number"], fmt(kind, row["level"], indent=True))
        for n, (column, value) in enumerate(zip(config.columns, row["values"]), start=1):
            if value is None or value == "":
                sheet.write_blank(r, n, None, fmt(kind))
            elif isinstance(value, (Decimal, int, float)):
                decimals = column.decimals if column.decimals is not None else 0
                sheet.write_number(r, n, float(value), fmt(kind, decimals=decimals, bold=row["has_children"]))
            else:
                sheet.write_string(r, n, value, fmt(kind, row["level"], indent=column.shrinkable))
        sheet.set_row(r, None, None, {"level": min(row["level"], 7)})

    if any(c.total for c in config.columns):
        r = len(rows) + 1
        for n, column in enumerate(config.columns, start=1):
            if column.total:
                decimals = column.decimals if column.decimals is not None else 0
                sheet.write_number(r, n, float(totals[column.name]), fmt(decimals=decimals, bold=True))

    book.close()
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{_filename(parent, "xlsx")}"'
    return response
