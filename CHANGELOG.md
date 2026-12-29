# Changelog

## 2.1.0

There are no new migrations. If you load the scripts yourself instead of with
`{% shoveboxlist_media %}`, add `shoveboxlist/vendor/Sortable.min.js` before `shoveboxlist.js`.

- The grip now also moves records up or down, like the number already did: one record or the whole
  selection, with everything under them. Sideways it still shoves: a vertical dead zone, and the
  direction you start in, keep the two apart. The records move along on the screen with their new
  numbers (with [SortableJS](https://github.com/SortableJS/Sortable) 1.15.7, included). Escape
  while dragging puts them back.
- New option `ShoveboxConfig.number_prefix(request, parent)`: what every number of a list starts
  with, e.g. `143A.` for 143A.1, 143A.1.1, …, also in the export and on the print page. The number
  column gets that much wider. The demo has a *Reference* field to try it.
- A number that does not fit in its column shows in full in a tooltip. `number_width` sets the
  width of that column; the demo now has room for its deepest level.
- A record moved to just behind a collapsed one no longer disappears into its hidden branch.

## 2.0.1

Recommended for everyone on 2.0.0: it could lose text that was still being typed.

**Changes existing lists:** records of type `C` (comments) no longer have a number, so the
records after them are numbered differently. To keep the numbering of 2.0.0, set
`unnumbered_types = ""` in your `ShoveboxConfig`. There are no new migrations.

- Comments (type `C`) no longer get a number and are not counted; records under a comment are
  numbered one level higher, among the comment's siblings. New option
  `ShoveboxConfig.unnumbered_types` (default `"C"`); set it to `""` to number every record
  type, as before, or if `C` means something else in your list (#5).
- Text that was still being typed got lost when the next action came from the keyboard or the
  menu (insert, shove, move, change the record type, …). Every action now saves that text first;
  if the server refuses it, the action stops and the text stays. Keys pressed right after Insert
  go to the new record. Quickly filling in several fields no longer gives a false "changed by
  someone else" on a slow connection.
- New option `ShoveboxConfig.insert_focus`: the column that gets the focus in a new record,
  e.g. `"description"`, so that you can insert and start typing. A new record outside the
  visible part of a scrolled list now scrolls into view.
- Popup with crispy-forms (#4): the template comment is no longer shown, `Row`/`Column` are side
  by side, values in a `FloatingField` are no longer cut off, and choice lists have their arrow.
- While shoving, the records under a record that cannot go further no longer jump along.

## 2.0.0

The first final release of version 2: a rewrite on [htmx](https://htmx.org), in which every
change is saved as you make it. See the [README](https://github.com/mrklbbrcht/django-shoveboxlist#readme) for all features.

### Coming from version 1 (0.9.x)

Version 2 does not work with code written for version 1 (inline formsets): the model, the form,
the list and the URLs are described differently, see *Using it in your project* in the README.
To stay on version 1: `pip install "django-shoveboxlist<2"`. Its code is the tag `v1.0` and the
branch `v1`. Version 2 needs Python 3.10+ and Django 5.2+.

### Coming from a 2.0.0 pre-release

- `print_template` is now the print page itself, no longer the popup behind *Print…*. If you
  set it to a popup of your own, move that to `print_popup_template`.
- Ctrl+Insert and Shift+Insert no longer insert a record, so that they copy and paste in text
  fields. Insert still does; "insert before" is in the menu.
- Ctrl+← / → now shove, as Alt+← / → do; Ctrl+↑ / ↓ change the record type.
- There are no new migrations since 2.0.0b1.

### New since 2.0.0b3

- Keyboard like a spreadsheet: arrows, Enter and PageUp/PageDown go from record to record in
  the same column, Ctrl+Home/End to the first and last one; Shift+arrows select.
- Shift+click anywhere in another record selects a range.
- Ctrl+C / Ctrl+X in a field without selected text copy / cut the record.
- Insert also works in an empty list.
- After deleting, the focus goes to the next record, so the keys keep working.
- *Print…* opens a print page with every record, subtotals and totals.
- `ShoveboxConfig.undo`: turn undo off, or use your own mechanism.
- The signal `shoveboxlist.signals.records_changed`, for changes that bypass `save()`.
- No more flicker when a level changes in a scrolled list.

## 2.0.0b3

- Shove the whole selection at once.

## 2.0.0b2

- One ModelForm is the source for the cells, the autosave, the column titles and the popup.
- Any widget works in a cell; the standard widgets have a fast path.

## 2.0.0b1

- First pre-release of version 2.
