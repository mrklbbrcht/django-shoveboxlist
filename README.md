# Django-Shoveboxlist 2 (htmx)

[![Watch the video of version 1](https://i9.ytimg.com/vi_webp/BFx_OxTRm7U/mq1.webp?sqp=CKTBlKcG-oaymwEmCMACELQB8quKqQMa8AEB-AH-CYACugWKAgwIABABGEogZShFMA8=&rs=AOn4CLD8a_ttc1HqHp-AzU4DYfU3k0UVSw)](https://www.youtube.com/watch?v=BFx_OxTRm7U)

A hierarchical list widget that combines a table and a tree. What the widget is and how it
behaves: [shoveboxlist_user.md](./shoveboxlist_user.md).

Version 2 is a rewrite on top of [htmx](https://htmx.org): the server is the single source of
truth, every action is a small request that saves immediately and returns only the HTML that
changed. Version 1 (inline formsets + vanilla JS) lives on the `master` branch.

> **Status: phase 4 of 5 — extras** (plus translations and themes).
> Display, editing, structure, and now expand/collapse, undo/redo, live numbering while
> shoving and export to Excel/CSV. Phase 5: packaging (browser tests, docs, PyPI).

| Phase | Content | Status |
| --- | --- | --- |
| 1 | Display: config, grid layout, levels, types, numbering, subtotals, shrinkable column | done |
| 2 | Editing: autosave per field, type switch, shoving (grip + keys), popup editor, version check | done |
| 3 | Structure: insert, delete, drag & drop, selection, context menu, cut/copy/paste | done |
| 4 | Extras: expand/collapse, undo/redo, live numbering preview, export | done |
| 5 | Packaging: browser tests, docs, PyPI | |

## Try the demo

```bash
python -m venv .venv && . .venv/bin/activate
pip install "Django>=5.2"
cd demo
python manage.py migrate
python manage.py loaddata kitchen
python manage.py createsuperuser   # optional: log in to share the clipboard between browsers
python manage.py runserver
```

Open http://localhost:8000/ for the kitchen quote. Drag the lower-right corner of the list to
narrow it: the description column shrinks, nothing scrolls sideways.

| Action | Mouse | Keyboard |
| --- | --- | --- |
| Edit a field | click and type; saved on leaving the field | Tab / Enter |
| Shove (with branch) | drag the grip | Alt+← / Alt+→, or ←/→ on the grip |
| Shove only the record | Shift + drag | Shift+Alt+← / Shift+Alt+→ |
| Next record type | the round button | Alt+T |
| Popup editor | double-click the record | Alt+Enter |
| Select | Ctrl/⌘+click | Ctrl+A all, Escape none |
| Context menu | right-click | Menu key or Shift+F10 |
| Insert a record | menu | Insert (Shift+Insert: before) |
| Move up / down (with branch) | drag the number | Alt+↑ / Alt+↓ |
| Copy / cut (with branches) | menu | Ctrl+C / Ctrl+X |
| Paste after / before | menu | Ctrl+V / Shift+Ctrl+V |
| Delete | menu | Delete |
| Collapse / expand | ▾ / ▸ at the number, menu *View* | ← / → on a focused record |
| Undo / redo | menu, *Undo* in the message after deleting | Ctrl+Z / Ctrl+Y (Ctrl+Shift+Z) |
| Export to Excel | menu *View* | |

Clipboard keys and Delete act on the record or selection when the record itself has focus (click
its number), not while you type in a field, where they keep their usual meaning.

Run the tests:

```bash
python -m pytest tests/          # the Django-free core
cd demo && python manage.py test kitchen
```

## Using it in your project

**1. Install** (from this branch for now), add `"shoveboxlist"` to `INSTALLED_APPS` (it needs
`django.contrib.auth` and sessions) and run `python manage.py migrate`: the app has three tables:
the clipboard and the settings of logged-in users, and the undo steps. Optional: `pip install xlsxwriter` for
the Excel export.

**2. Model**: subclass `ShoveboxItem`. It adds `position`, `level`, `recordtype`,
`collapsed` and `version`. Add a ForeignKey to the object that owns the list.

```python
from shoveboxlist.models import ShoveboxItem

class QuoteLine(ShoveboxItem):
    class RecordType(models.TextChoices):
        N = "N", "Price item"
        T = "T", "Title"
        C = "C", "Comment"

    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name="lines")
    recordtype = models.CharField(max_length=1, choices=RecordType.choices, default="N")
    description = models.CharField(max_length=120, blank=True)
    quantity = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    unit_price = models.DecimalField(max_digits=9, decimal_places=2, default=0)

    @property
    def amount(self):
        return self.quantity * self.unit_price
```

**3. Configure the list** in one class:

```python
from shoveboxlist import ShoveboxConfig, Column, Computed

class QuoteLines(ShoveboxConfig):
    model = QuoteLine
    parent_field = "quote"
    max_level = 6
    types = dict(QuoteLine.RecordType.choices)
    columns = [
        Column("description", shrinkable=True),               # visible for every type
        Column("quantity", width="8ch", visible_for="N"),
        Column("unit_price", width="10ch", visible_for="N"),
        Computed("amount", width="11ch", visible_for="N",
                 subtotal=True, total=True),                  # branch sums on titles + footer total
    ]
```

`visible_for` replaces the `'110'` visibility masks of version 1. The shrinkable column also
takes over the hidden columns next to it, so a title or comment gets all the free room.

**4. URLs and template**

```python
# urls.py
path("quote/<int:parent_pk>/lines/", include(QuoteLines.urls())),
```

If you include them inside an app namespace (`app_name = "kitchen"`), tell the config:
`url_namespace = "kitchen:quotelines"`.

```django
{% load shoveboxlist %}
<head>{% shoveboxlist_media %}</head>
<body hx-headers='{"X-CSRFToken": "{{ csrf_token }}"}'>
  {% shoveboxlist "quotelines" quote %}
</body>
```

`{% shoveboxlist_media %}` loads htmx 2 from jsDelivr. In production, host it yourself and set
`SHOVEBOXLIST_HTMX_URL` (or set it to `""` when your page already loads htmx). No htmx
extensions are needed: structural changes replace the list (`outerHTML`) and the script puts
focus and scroll position back.

## Rules and options

- **Levels**: a record is at most one level deeper than the record above it, and never deeper
  than `max_level`. Invalid stored levels are corrected when the list is shown.
- **Numbering**: `1`, `1.1`, `1.1.2`, … computed from order and level, never stored. Replace it
  with your own function `numbering(path, item) -> str`, where `path` is a tuple like `(1, 2, 3)`:

  ```python
  class QuoteLines(ShoveboxConfig):
      numbering = staticmethod(lambda path, item: "-".join(f"{n:02}" for n in path))
  ```
- **Permissions**: override `has_permission(request, parent)` (view), `can_edit(request, parent)`
  (read-only when False) and/or `get_queryset(request, parent)`.
- **Narrow screens**: `Column(..., hide_below="36rem")` folds a column away when the list is
  narrower (CSS container queries), so the list fits a smartphone; on narrow lists the steps
  and the number column also get smaller.
- **Popup editor**: by default the record type and the editable columns, with a resizable
  text area for the shrinkable column and long texts. In the list, a `TextField` column is a
  text area one line high that grows while you edit it, so line breaks are kept. `edit_form` is any ModelForm. For django-crispy-forms set
  `dialog_template = "shoveboxlist/dialog_crispy.html"` and give the form a `FormHelper` with
  `form_tag = False` (or none: then `|crispy` is used); or point `dialog_template` at your own.
- **Editing**: every editable column is saved on its own (`modelform_factory` with that one field,
  so model validation applies). `Column(..., editable=False)` makes a column read-only; the popup
  uses `edit_form` or, by default, the record type plus the editable columns.
- **Structure**: actions work on the selection, else on the current record, always with
  their branches (deleting is the exception: what was under a deleted record moves up one
  level). A moved or pasted block keeps its own level where the level rule allows it.
  The clipboard is kept per logged-in user in the database, so copy in one browser and paste
  in another works; anonymous users have it per session. You can paste into another list of
  the same kind (e.g. another quote); a cut is pasted once. Shift+right-click gives the
  browser's own menu. Override `new_item(request, parent)` for the
  defaults of inserted records and `copy_item(item, parent)` to copy related objects.
- **Undo/redo**: every change (a field, a shove, a move, a paste, …) first stores a snapshot
  of the list(s) involved (table `shoveboxlist_undostep`, the last 25 per user and list).
  Undo restores it with the same primary keys. When the list has changed since (someone else,
  or you in another window), undo is refused rather than throwing that work away. Collapsing
  is a view setting and not undoable.
- **Export**: `export/` gives an .xlsx with Excel outline groups per level (needs
  `xlsxwriter`; without it, or with `?format=csv`, a CSV with `;` separators).
- **Versions**: each save increments `version`. A stale version gives HTTP 409; the list reloads
  and says why.
- **htmx config**: the script adds one rule to `htmx.config.responseHandling` so that 422
  responses (validation errors) are swapped.
- **Looks**: everything is CSS custom properties on `.sbl` (`--sbl-indent`, `--sbl-T`,
  `--sbl-C`, `--sbl-selected`, …). Templates `shoveboxlist/widget.html` and `row.html` can be
  overridden.

## Languages

All texts (menu, messages, buttons, popup) go through Django's translation system; English is
the default and a Dutch translation is included. The menu is the template
`shoveboxlist/menu.html`, the texts the script shows come from
`ShoveboxConfig.client_messages()`; override either to change them. Add a language with
`django-admin makemessages -l <code>` in `src/shoveboxlist`. In the demo, switch the language in
the header.

## Settings (per user)

*Settings…* in the menu opens a popup with the width (as the page, or the full width of the
window, breaking out of the page's container), the height of the list, the size of the column
titles, the density (normal,
compact, or touch: larger records, grips and buttons, long-press opens the menu), the
language, light/dark and the theme. Every setting defaults to "as the environment": the
active Django language, the page's Bootstrap theme and colour mode or the system's, and
`SHOVEBOXLIST_THEME` (override `environment_theme(request)` to decide per request). They are
kept per logged-in user (table `shoveboxlist_preference`), else in the session.

## Themes

Every colour, the font and the radius are CSS custom properties on `.sbl` (and on the menu,
popup and messages): `--sbl-bg`, `--sbl-fg`, `--sbl-row-N`, `--sbl-row-T` (ledger green,
`rgb(207, 224, 210)`), `--sbl-row-C`, `--sbl-selected`, `--sbl-accent`, `--sbl-grip-1..4`, … —
see the top of `shoveboxlist.css`. Override them in your own stylesheet, or use the Bootstrap
theme, which maps them to Bootstrap 5.3's CSS variables, so the list follows any Bootswatch
theme and `data-bs-theme="dark"`:

```python
SHOVEBOXLIST_THEME = "bootstrap"
```

Which theme a list shows: the user's setting, else `SHOVEBOXLIST_THEME` (`"bootstrap"`, or empty
for the built-in look: light, with a dark mode the user can choose in the settings). Your own theme: put
`themes/<name>.css` in a `static/shoveboxlist/` folder of your project, scope its rules with
`[data-sbl-theme="<name>"]` (see `themes/bootstrap.css`; there, titles take the theme's
accent colour `--bs-primary`, changeable with `--sbl-title-accent`) and list it in `SHOVEBOXLIST_THEMES`
so users can pick it. The demo has a theme picker with all Bootswatch themes and a dark switch.

## Design

See the design proposal (Dutch) for the full plan: autosave per field with undo, structural
changes re-rendered server-side and swapped in as a whole, a version number per record to
detect concurrent edits, and the WAI-ARIA `treegrid` role with `aria-level` for accessibility.

## History

The shoveboxlist was published by Mark Libbrecht in the April 2001 edition of FoxTalk Magazine,
*"You Can Push it Around in Your... ShoveBoxList"*, first implemented in Visual FoxPro.
