# django-shoveboxlist

**A hierarchical list widget for Django that is a table and a tree at the same time.**
Every record is a row with columns, and you *shove* it left or right to change its level in the
tree; you drag it up or down to move it. Numbering (1, 1.1, 1.1.2 …), subtotals and totals
follow automatically.
Version 2 is built on [htmx](https://htmx.org): every change is saved as you make it.

![A quote as a shoveboxlist](https://raw.githubusercontent.com/mrklbbrcht/django-shoveboxlist/master/docs/images/overview.png)

Typical uses: bills of quantities, quotes and estimates, specifications, outlines, checklists —
anything that is a list of lines with a structure of titles, items and comments.

## Contents

- [Features](#features)
- [Try the demo](#try-the-demo)
- [Using it in your project](#using-it-in-your-project)
- [Configuration](#configuration)
- [Working with the list](#working-with-the-list)
- [Settings, themes and languages](#settings-themes-and-languages)
- [Printing](#printing)
- [Undo](#undo)
- [How it works](#how-it-works)
- [Development](#development)
- [History](#history)
- [Licence](#licence)

## Features

- **Table and tree in one**: a flat, ordered list in which every record has a level. The tree
  follows from order and level; a record is at most one level deeper than the one above it.
- **Shoving**: drag the grip sideways (or Ctrl+←/→, Alt+←/→) to change a record's level, with or without
  what is under it. The numbering follows live.
- **Moving**: drag the same grip (or the number) up or down (or Alt+↑/↓) to move a record, or all
  selected records, with everything under them. The records and their numbers move along while you
  drag; Escape puts them back. A dead zone keeps shoving and moving apart.
- **Numbering your way**: a prefix per list (143A.1, 143A.1.1 …), a numbering function of your
  own, and record types without a number (comments, by default). A number too long for its column
  shows in full in a tooltip.
- **Record types** with their own columns and colours: items, titles and comments by
  default (an item can be a price item, a line of a bill of quantities, …) (`visible_for="NT"` per column); a 3D button cycles through them.
- **Saved as you type**: one field at a time, with validation; computed columns, subtotals per
  title and totals are refreshed without disturbing your typing. Text you are still typing is
  saved before any other action; insert a record and go on typing right away.
- **Structure**: insert, delete and cut/copy/paste with branches —
  also between two lists (another quote) and between browsers of the same user.
- **Undo and redo** of every change, refused when someone else changed the list since.
- **Expand and collapse** branches; **export** to Excel with outline groups per level, or CSV.
- **Popup editor** for a whole record (double-click), any ModelForm, crispy-forms ready.
- **Several users**: a version per record catches concurrent edits.
- **Per-user settings**: width, height, density (compact, normal, touch), size of the column
  titles, long texts, language, light/dark, theme.
- **Looks**: themable through CSS custom properties; a Bootstrap 5.3 theme follows any
  Bootswatch theme and dark mode. Never scrolls sideways: a shrinkable column absorbs the
  indentation and columns fold away on narrow screens.
- **Keyboard like a spreadsheet**: arrows, Enter, PageUp/PageDown go from record to record in the
  same column; Shift+arrows select.
- **Translatable** (English, Dutch included), **keyboard and touch friendly**, ARIA `treegrid`.
- **Small**: htmx, SortableJS (included) and one script of its own.

## Try the demo

```bash
git clone https://github.com/mrklbbrcht/django-shoveboxlist.git
cd django-shoveboxlist
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install "Django>=5.2" xlsxwriter
cd demo
python manage.py migrate
python manage.py loaddata kitchen
python manage.py createsuperuser                     # optional: log in to share the clipboard
python manage.py runserver
```

Open <http://localhost:8000/>: a kitchen quote. The header has a theme picker (all Bootswatch
themes, dark mode), a language switch and a *Reference* field, the prefix of the numbers.
To try it on a phone or tablet on your network, start
the server with `python manage.py runserver 0.0.0.0:8000` and open `http://<your computer's
IP>:8000/` there.

## Using it in your project

Requirements: Python 3.10+, Django 5.2 or 6.0, `django.contrib.auth` and sessions.
Optional: `xlsxwriter` (Excel export), `django-crispy-forms` (popup editor layout).

**1. Install and migrate.**

```bash
pip install django-shoveboxlist
```

Coming from version 1 (0.9.x)? Version 2 is a rewrite and does not work with code written for
version 1: stay there with `pip install "django-shoveboxlist<2"`, or see the
[changelog](https://github.com/mrklbbrcht/django-shoveboxlist/blob/master/CHANGELOG.md).

Add `"shoveboxlist"` to `INSTALLED_APPS` and run `python manage.py migrate`. The app has three
tables of its own: the clipboard and the settings of logged-in users, and the undo steps.

**2. The model.** Subclass `ShoveboxItem`; it adds `position`, `level`, `recordtype`,
`collapsed` and `version`. Add a ForeignKey to the object that owns the list:

```python
from django.db import models
from django.utils.translation import gettext_lazy as _
from shoveboxlist.models import ShoveboxItem


class QuoteLine(ShoveboxItem):
    class RecordType(models.TextChoices):
        N = "N", _("Price item")
        T = "T", _("Title")
        C = "C", _("Comment")

    quote = models.ForeignKey("Quote", on_delete=models.CASCADE, related_name="lines")
    recordtype = models.CharField(max_length=1, choices=RecordType.choices, default="N")
    description = models.TextField(_("description"), blank=True, default="")
    quantity = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    unit_price = models.DecimalField(max_digits=9, decimal_places=2, default=0)

    @property
    def amount(self):
        return self.quantity * self.unit_price
```

**3. A form** — the single source for editing. Its widgets render the cells of the list,
its fields and `clean_<field>()` methods validate every autosave, its labels are the column
titles, and it is the popup editor:

```python
from django import forms


class QuoteLineForm(forms.ModelForm):
    class Meta:
        model = QuoteLine
        fields = ["recordtype", "description", "quantity", "unit_price"]
        labels = {"quantity": _("Qty"), "unit_price": _("Price")}
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}   # one line high in the list

    def clean_quantity(self):
        if self.cleaned_data["quantity"] < 0:
            raise forms.ValidationError(_("The quantity cannot be negative."))
        return self.cleaned_data["quantity"]
```

Any widget works in a cell: dates, checkboxes, foreign keys (their choices are read once per
list), your own. Without a form, one is generated from the editable columns. The standard
widgets (text, number, e-mail, URL, text area, select, checkbox) are written by a fast path
that produces the same HTML as Django's templates, so long lists stay quick; other widgets
use their own templates.

**4. The list**, described in one class:

```python
from shoveboxlist import Column, Computed, ShoveboxConfig


class QuoteLines(ShoveboxConfig):
    model = QuoteLine
    parent_field = "quote"
    form = QuoteLineForm
    types = dict(QuoteLine.RecordType.choices)
    columns = [
        Column("description", shrinkable=True),                     # every record type
        Column("quantity", width="8ch", visible_for="N", hide_below="30rem"),
        Column("unit_price", width="10ch", visible_for="N", hide_below="36rem"),
        Computed("amount", label=_("Amount"), width="11ch", visible_for="N",
                 subtotal=True, total=True),                        # sums on titles + total
    ]
```

A column that is not in the form is shown but not edited.

**5. URLs and template.**

```python
# urls.py
path("quote/<int:parent_pk>/lines/", include(QuoteLines.urls())),
```

```django
{% load shoveboxlist %}
<head>{% shoveboxlist_media %}</head>
<body>
  {% shoveboxlist "quotelines" quote %}
</body>
```

`{% shoveboxlist_media %}` loads the stylesheets, htmx 2 (from jsDelivr), SortableJS (included) and the script. In
production, host htmx yourself and set `SHOVEBOXLIST_HTMX_URL`, or set it to `""` when your
pages already load htmx. If you include the URLs inside an app namespace, tell the list:
`url_namespace = "myapp:quotelines"`.

## Configuration

### `ShoveboxConfig`

| Attribute | Default | Meaning |
| --- | --- | --- |
| `model`, `parent_field` | — | the record model and its ForeignKey to the owner of the list |
| `columns` | `[]` | `Column` and `Computed` objects, left to right |
| `types` | Item / Title / Comment | record types: key → label |
| `max_level` | `6` | deepest level |
| `numbering` | `dotted` | `f(path, item) -> str`; `path` is a tuple such as `(1, 2, 3)` |
| `number_prefix(request, parent)` | `""` | classmethod: what every number of this list starts with, e.g. `"143A."` for 143A.1, 143A.1.1 |
| `unnumbered_types` | `"C"` | record types without a number, not counted, e.g. `"CX"`; `""` numbers every type |
| `number_label`, `number_width` | `"#"`, `"9ch"` | the number column |
| `indent` | `"1.5rem"` | one step of indentation |
| `form` | generated from the editable columns | the ModelForm behind the cells, the autosave and the popup |
| `edit_form` | `form` | another ModelForm for the popup only |
| `insert_focus` | the first field | column that gets the focus in a new record, e.g. `"description"` |
| `dialog_template` | `shoveboxlist/dialog.html` | `shoveboxlist/dialog_crispy.html` for crispy-forms |
| `print_template` | `shoveboxlist/print.html` | the print page of *Print…* (see [Printing](#printing)) |
| `print_popup_template` | `None` | a popup of yours shown first by *Print…* |
| `undo` | `"snapshot"` | `None` turns undo off; or your own mechanism (see [Undo](#undo)) |
| `default_preferences` | `{}` | settings a user starts with, e.g. `{"width": "custom", "custom_width": "1100"}` |
| `url_namespace` | the class name in lower case | when the URLs are included in a namespace |
| `name` | the class name in lower case | name in `{% shoveboxlist "<name>" … %}` |

Hooks (class methods) to override: `has_permission(request, parent)` (may view),
`can_edit(request, parent)` (read-only when False), `get_queryset(request, parent)`,
`new_item(request, parent)` (defaults of inserted records), `copy_item(item, parent)` (also copy
related objects), `environment_theme(request)`, `client_messages()` (texts of the script).

**A prefix for the numbers.** For a list that is part of a larger file, whose numbers start with
its reference (143A.1, 143A.1.1 …; here `reference` is a field of your own on the quote):

```python
class QuoteLines(ShoveboxConfig):
    ...
    number_width = "18ch"      # room for the number itself; the prefix comes on top

    @classmethod
    def number_prefix(cls, request, parent):
        return f"{parent.reference}." if parent.reference else ""
```

The prefix is also in the export and on the print page, and follows live while shoving and
dragging. With a `numbering` function of your own, the numbers follow when you let go.

### `Column(name, …)` and `Computed(name, func=None, …)`

| Option | Meaning |
| --- | --- |
| `label` | column title (default: the form's label, else the field's `verbose_name`); use `gettext_lazy` |
| `width` | CSS width, e.g. `"10ch"` |
| `shrinkable` | takes the remaining width and absorbs the indentation; one per list |
| `visible_for` | record types that show the column, e.g. `"NT"`; default all |
| `hide_below` | fold the column away when the list is narrower, e.g. `"36rem"` |
| `align`, `decimals` | right-aligned numbers by default; decimals from the field |
| `show_value` | for choice fields: show the stored value (a short code) instead of the label in the list; the popup keeps the labels |
| `editable` | `False` for a read-only column |
| `subtotal`, `total` | branch sums on records with children; grand total in the footer |

`Computed` takes a model property of the same name, or `func(item)`.

### Settings (`settings.py`)

| Setting | Meaning |
| --- | --- |
| `SHOVEBOXLIST_THEME` | `"bootstrap"`, one of your own themes, or `""` for the built-in look |
| `SHOVEBOXLIST_THEMES` | names of your own themes, `static/shoveboxlist/themes/<name>.css` |
| `SHOVEBOXLIST_HTMX_URL` | where htmx 2 comes from; `""` if your pages load it |

## Working with the list

Every change is saved immediately. Right-click (long-press on touch screens) for the menu.

| Action | Mouse | Keyboard |
| --- | --- | --- |
| Edit a field | click and type; saved when you leave the field | Tab, or the keys below |
| Previous / next record (same column) | | ↑ / ↓; Shift+Enter / Enter (saves the field) |
| A screen up / down | | PageUp / PageDown |
| First / last record | | Ctrl+Home / Ctrl+End |
| Lines in a long text | | ↑ / ↓ (to the next record from the first/last line), Ctrl+Enter for a new line |
| Undo the typing in a field | | Escape (pressed again: select none and go to the record itself) |
| Shove (with what is under it) | drag the grip sideways | Ctrl+← / Ctrl+→, or Alt+← / Alt+→ |
| Shove only the record | Shift + drag | Shift+Ctrl+← / →, or Shift+Alt+← / → |
| Shove the selection | select, then shove one of them | the same |
| Next / previous record type | the round button | Ctrl+↓ (or Alt+T) / Ctrl+↑ |
| Popup editor | double-click | Alt+Enter |
| Move (with branch) | drag the number or the grip up or down | Alt+↑ / Alt+↓ |
| Move the selection | select, then drag one of them up or down | the same |
| Insert a record | menu (also "before") | Insert |
| Select | Ctrl/⌘+click one, Shift+click anywhere in another record a range | Shift+↑ / ↓ from the record you are in, Ctrl+A all, Escape none |
| Copy / cut / paste | menu | Ctrl+C / Ctrl+X / Ctrl+V (Shift: before); in a field without selected text, Ctrl+C / Ctrl+X copy / cut the record |
| Delete | menu | Delete |
| Undo / redo | menu, or *Undo* in the message | Ctrl+Z / Ctrl+Y |
| Collapse / expand | ▾ / ▸ at the number, menu | ← / → on a record |
| Open a choice list | click | F4 or Space |
| Export to Excel | menu | |
| Print | menu | |
| Wider / narrower | drag the lower-right corner (width setting "adjustable") | |

The grip does both: sideways it shoves, up or down it moves. The direction you start in counts
until you let go, and going up or down only starts after about half a record, so a hand that
is not quite steady still shoves. Escape while dragging puts the records back.

Clipboard keys and Delete act on records when a record has focus (click its number, press Escape
in a field, or select with Shift+↑ / ↓: the focus then goes to the record). In a field, Ctrl+C and
Ctrl+X copy or cut the record when no text is selected, the text when it is; Ctrl+V, Delete and
the other keys keep their usual meaning there. Shift+click inside the field you are in still
selects text. A plain arrow (without Shift) clears the selection, as in a spreadsheet; records in
a collapsed branch are skipped and not selected. Enter on the record type button or ▾ / ▸ still
presses that button. Shift+right-click gives the browser's own menu.

On a Mac, Cmd takes the place of Ctrl (Cmd+↑ / ↓ for the record type, Cmd+Fn+← / → for
the first and last record, Fn+↑ / ↓ for a screen up or down); shove with Option+← / →, as
Ctrl+← / → switches desktops there. Cmd+← / → keep going to the start and end of the line.

## Settings, themes and languages

**Settings per user.** *Settings…* in the menu: width (as the page, the full window, or
adjustable: drag the lower-right corner, and the width is remembered), height,
density (normal, compact, touch: about 44 px targets for fingers), size of the column titles,
long texts (keep the height of the records, or grow while editing), language, light or dark,
theme. Each defaults to "as the environment". Stored per logged-in user, else in the session.

**Themes.** Every colour, the font and the radius are CSS custom properties (`--sbl-bg`,
`--sbl-row-T`, `--sbl-accent`, …; see the top of `shoveboxlist.css`). The built-in look is light,
with ledger-green titles and an optional dark mode. With `SHOVEBOXLIST_THEME = "bootstrap"` the
list takes Bootstrap 5.3's variables, so it follows any Bootswatch theme and
`data-bs-theme="dark"`; titles take the theme's accent colour (`--sbl-title-accent`). Your own
theme: a stylesheet scoped to `[data-sbl-theme="<name>"]`, listed in `SHOVEBOXLIST_THEMES`.

**Languages.** All texts go through Django's translation system; English and Dutch are
included. The list follows the active language, or the user's setting. The context menu is the
template `shoveboxlist/menu.html`. Add a language with `django-admin makemessages -l <code>`
in `src/shoveboxlist`.

## Printing

*Print…* in the menu opens a print page in a new tab and starts the browser's print dialog
(also *Save as PDF*). It has the title of the list and the date, every record (collapsed
branches included) indented per level, subtotals, the totals at the bottom, the column titles
on every page, and no record split over two pages. Titles are shaded, comments in italics.
`?autoprint=0` shows the page without opening the dialog.

Your own look (a letterhead, page totals, …):

- **Another template**: set `print_template`. It gets `title`, `parent`, `config`, `columns`,
  `rows` (each with `number`, `level`, `recordtype`, `has_children` and `cells`: `text` and
  `css`), `footer` (the totals, or `None`) and `autoprint`.
- **A popup first**: set `print_popup_template`, for example with choices (all records or the
  selection, with or without prices) and a link to the print page (`{{ request.path }}` without
  `?popup=1`, or a view of yours). It gets `parent` and `config`.
- **Your own data**: `shoveboxlist.export.export_rows(config, request, parent)` gives every
  record with its number, level, type and column values, and the totals; turn it into a PDF
  with e.g. WeasyPrint.
- **Replace the view**: subclass `shoveboxlist.views.PrintView` and put your class in the
  URL patterns in place of `print/` (copy `ShoveboxConfig.urls()` into your subclass).

The Excel export (*Export to Excel*) gives a grouped sheet as well.

## Undo

By default every change can be undone (Ctrl+Z, the menu, *Undo* in the message): before a
change, the records of the list(s) involved are saved as a snapshot in the table `UndoStep`
(25 steps per user and list). An undo is refused when someone changed the list since.

An app with its own mechanism (django-reversion, an audit log, …) chooses with `undo`:

- `undo = None`: off. *Undo* and *Redo* leave the menu and the message, Ctrl+Z keeps its
  usual meaning, nothing is written to `UndoStep`.
- `undo = "myapp.undo"` (a dotted path) or an object with `record(request, config, parent,
  parent_pks, label)` (returns a step), `finish(step, config)`, `discard(step)`, `undo(request,
  config, parent)` and `redo(…)` (return the label of the step) and `CannotUndo` (an exception
  class; its message is shown). `shoveboxlist/undo.py` is the example. With django-reversion,
  `record` can for instance open a `reversion.create_revision()` with the label as comment.

Some changes do not call `save()` (moving, shoving, deleting and collapsing many records at
once use `bulk_update`, `QuerySet.update()` and `QuerySet.delete()`), so Django's `post_save`
and `post_delete` signals do not see them. The signal `shoveboxlist.signals.records_changed`
does: it is sent after each of those with `sender` (the config class), `action` (`"order"`,
`"level"`, `"delete"`, `"collapse"`), `pks` and `fields`.

## How it works

The server is the single source of truth. Each action is a small htmx request that saves at
once and answers with HTML: a field edit refreshes only what derives from it (computed cells,
subtotals, totals, the record's version) out of band, so focus stays where you type; a
structural change returns the whole list, after which the script restores focus, selection
and scroll position. The tree logic (numbering, the level rule, shoving, moving, fitting a
pasted block, subtotals) is plain Python in `tree.py`, without Django. The script handles only
what must react without a round trip: live shoving, selection, drag & drop, the context menu,
keys, tooltips. Undo stores a snapshot of the lists involved before each change.

| Endpoint (under the list's URL) | What |
| --- | --- |
| `GET ""` | the whole list |
| `POST <pk>/field/<name>/`, `<pk>/level/`, `<pk>/type/`, `<pk>/toggle/` | one record |
| `GET/POST <pk>/edit/`, `settings/`; `POST settings/width/`; `GET print/` | popup editor, settings, dragged width, print |
| `POST insert/`, `delete/`, `move/`, `clipboard/`, `paste/`, `toggle-all/`, `undo/`, `redo/` | structure |
| `GET export/` | `.xlsx`, or `?format=csv` |

## Development

```bash
python -m pytest tests/                  # the Django-free core (tree.py)
cd demo && python manage.py test kitchen # the views, with the demo app
python manage.py sbl_benchmark --records 200 1000   # time rendering a whole list
```

Layout: `src/shoveboxlist/` (the app), `demo/` (a project with the kitchen quote),
`tests/` (core tests). Version 1 (inline formsets, Django + vanilla JavaScript) is the tag
`v1.0` / the `v1` branch.

## History

The ShoveBoxList was designed by Mark Libbrecht and published in FoxTalk magazine, April 2001:
[*"You Can Push it Around in Your… ShoveBoxList"*](https://github.com/mrklbbrcht/django-shoveboxlist/blob/master/shoveboxlist_user.md), first implemented
in Visual FoxPro, then as a Django app with inline formsets (version 1, 2023), and now on htmx
(version 2). [Watch version 1 in action](https://www.youtube.com/watch?v=BFx_OxTRm7U)
(a video of the more powerful version 2 is being prepared).

## Licence

MIT — see [LICENSE](https://github.com/mrklbbrcht/django-shoveboxlist/blob/master/LICENSE). Copyright © 2001–2026 Mark Libbrecht.
