/* django-shoveboxlist 2 — the thin client layer.
 *
 * Only what has to react without a round trip lives here:
 *   - shoving: live feedback while the grip (an <input type=range>) moves,
 *     Ctrl+←/→ or Alt+←/→ from anywhere in a record, Shift = without children;
 *   - spreadsheet keys: ↑/↓, Enter/Shift+Enter, PageUp/PageDown, Ctrl+Home/End go to
 *     another record in the same column (in a long text ↑/↓ first go through its
 *     lines); Ctrl+Enter: a new line; Ctrl+↑/↓: previous/next record type;
 *   - selection: Shift+↑/↓, Shift+click (anywhere in another record), Ctrl/Cmd+click;
 *     a plain arrow or Escape clears it (Escape in a field first undoes the typing,
 *     then goes to the record); Ctrl+C/X in a field without selected text copy/cut
 *     the record;
 *     re-applied after every swap;
 *   - the popup editor (<dialog>), opened by double-click or Alt+Enter;
 *   - Alt+T (or Ctrl+↓): next record type;
 *   - context menu, clipboard keys, vertical drag & drop (by the number or the grip,
 *     with SortableJS: vendor/Sortable.min.js);
 *   - error handling: 422 (validation) is swapped, 409 (conflict) reloads the list.
 * Everything else is plain htmx attributes rendered by the server.
 */
(() => {
  "use strict";

  const LIST = "[data-sbl]";
  const ROW = ".sbl-row";
  const selections = new Map(); // list id -> Set of record pks

  // ---------------------------------------------------------------- texts
  // Translated by Django (ShoveboxConfig.client_messages) and put in the list as
  // JSON; these English texts are only the fallback.
  const DEFAULT_TEXTS = {
    deleted: "{n} record(s) deleted.",
    undo: "Undo",
    confirmDeleteOne: "Delete this record? What is under it moves up one level.",
    confirmDeleteMany: "Delete these {n} records? What is under them moves up one level.",
    copied: "Copied: {n} record(s) with what is under them. Paste with Ctrl+V or the menu.",
    cut: "Cut: {n} record(s) with what is under them. Paste with Ctrl+V or the menu.",
    conflict: "Changed by someone else. The list has been reloaded.",
    couldNotSave: "Could not save ({status}).",
    noConnection: "No connection: the change was not saved.",
  };

  function t(list, key, values = {}) {
    let texts = DEFAULT_TEXTS;
    const script = list && document.getElementById(`${list.id}-messages`);
    if (script) {
      try { texts = { ...DEFAULT_TEXTS, ...JSON.parse(script.textContent) }; } catch (e) { /* keep defaults */ }
    }
    return (texts[key] || key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? values[name] : match));
  }

  /** Give an element outside the list (menu, popup, message) the list's theme,
   *  light/dark mode and density, so it looks like it belongs to it. */
  function skin(element, list) {
    if (!element || !list) return element;
    for (const name of ["data-sbl-theme", "data-sbl-mode", "data-bs-theme"]) {
      const value = list.getAttribute(name);
      if (value) element.setAttribute(name, value);
      else element.removeAttribute(name);
    }
    for (const density of ["is-compact", "is-touch"]) {
      element.classList.toggle(density, list.classList.contains(density));
    }
    return element;
  }

  // ---------------------------------------------------------------- htmx setup
  document.addEventListener("DOMContentLoaded", () => {
    if (window.htmx) {
      // Validation errors (422) carry the cell with its message: swap them.
      htmx.config.responseHandling.unshift({ code: "422", swap: true, error: false });
    }
    document.querySelectorAll(LIST).forEach(applySelection);
  });

  // ---------------------------------------------------------------- selection
  const selectionOf = (list) => {
    if (!selections.has(list.id)) selections.set(list.id, new Set());
    return selections.get(list.id);
  };

  function applySelection(list) {
    const selected = selectionOf(list);
    for (const row of list.querySelectorAll(ROW)) {
      const on = selected.has(row.dataset.pk);
      row.classList.toggle("is-selected", on);
      row.setAttribute("aria-selected", on ? "true" : "false");
    }
  }

  document.addEventListener("click", (event) => {
    const row = event.target.closest(ROW);
    if (!row || !(event.ctrlKey || event.metaKey)) return;
    if (event.target.closest("input, select, button, textarea")) return;
    const list = row.closest(LIST);
    const selected = selectionOf(list);
    const pk = row.dataset.pk;
    selected.has(pk) ? selected.delete(pk) : selected.add(pk);
    applySelection(list);
    event.preventDefault();
  });

  // ---------------------------------------------------------------- shoving
  const levelOf = (row) => Number(row.dataset.level);
  const rowsAfter = function* (row) {
    for (let next = row.nextElementSibling; next; next = next.nextElementSibling) {
      if (next.matches(ROW)) yield next;
    }
  };

  /** The records that shove together with ``row``: the selection, when ``row`` is in it. */
  function shovingTogether(list, row) {
    const selected = selectionOf(list);
    return selected.size > 1 && selected.has(row.dataset.pk) ? selected : new Set([row.dataset.pk]);
  }

  function previewShove(range) {
    const row = range.closest(ROW);
    const list = row.closest(LIST);
    const max = Number(list.dataset.maxLevel);
    const only = document.getElementById(`${row.id}-only`)?.value === "1";
    const together = shovingTogether(list, row);
    const rows = [...list.querySelectorAll(ROW)];

    const original = rows.map(levelOf);

    // As tree.shove_many on the server: the selected records move from top to bottom,
    // each with its branch (always when moving left); a selected record inside a moving
    // branch moves once; a record stops one level below the record above it.
    const levelsAfter = (delta) => {
      const moveChildren = !only || delta < 0;
      let levels = [...original];
      let movingUntil = -1;
      rows.forEach((r, n) => {
        if (n <= movingUntil || !together.has(r.dataset.pk)) return;
        const old = levels[n];
        levels[n] = Math.max(0, Math.min(old + delta, n ? levels[n - 1] + 1 : 0, max));
        if (moveChildren) {
          for (let j = n + 1; j < levels.length && levels[j] > old; j++) levels[j] += levels[n] - old;
          movingUntil = n;
          while (movingUntil + 1 < levels.length && original[movingUntil + 1] > original[n]) movingUntil++;
        }
        let previous = -1;
        levels = levels.map((level) => (previous = Math.max(0, Math.min(level, previous + 1, max))));
      });
      return levels;
    };

    // The server gets the level where the shoved record ends up. When the level rule
    // stops it earlier than the grip, the others move by that smaller step too.
    const index = rows.indexOf(row);
    let delta = Number(range.value) - original[index];
    let levels = levelsAfter(delta);
    while (levels[index] - original[index] !== delta) {
      const reached = levels[index] - original[index];
      if (Math.abs(reached) >= Math.abs(delta)) break;
      delta = reached;
      levels = levelsAfter(delta);
    }
    rows.forEach((r, n) => {
      r.style.setProperty("--level", levels[n]);
      const grip = r.querySelector(".sbl-shove");
      if (grip && grip !== range) grip.value = levels[n];   // keep each grip on its record
    });
    range.value = row.style.getPropertyValue("--level");
    previewNumbers(list);
  }

  // Send the selection along when a selected record is shoved.
  document.addEventListener("htmx:configRequest", (event) => {
    const range = event.detail.elt;
    if (!range?.matches?.(".sbl-shove")) return;
    const row = range.closest(ROW);
    const together = shovingTogether(row.closest(LIST), row);
    if (together.size > 1) event.detail.parameters.ids = [...together].join(",");
  });


  /** Live preview of the default numbering (1, 1.1, 1.1.2) while shoving.
   *  The server sends the real numbers when the grip is released.
   *  Same rule as tree.build_tree: a record with data-unnumbered has no number and is
   *  not counted; what is under it is numbered one level higher. The value is how many
   *  numbers its collapsed branch takes. */
  function previewNumbers(list) {
    if (list.dataset.numbering !== "dotted") return;
    const prefix = list.dataset.numberPrefix || "";   // ShoveboxConfig.number_prefix
    const counters = [];
    const unnumbered = [];       // levels of the unnumbered records this one is under
    for (const row of rowsOf(list)) {
      const level = Number(row.style.getPropertyValue("--level") || row.dataset.level);
      while (unnumbered.length && unnumbered[unnumbered.length - 1] >= level) unnumbered.pop();
      const depth = level - unnumbered.length;
      const skip = row.dataset.unnumbered !== undefined;
      const count = skip ? Number(row.dataset.unnumbered) : 1;
      if (skip) unnumbered.push(level);
      if (count) {
        counters.length = Math.min(counters.length, depth + 1);
        while (counters.length < depth) counters.push(1);
        counters[depth] = (counters[depth] || 0) + count;
      }
      const number = row.querySelector(".sbl-number");
      if (number) number.textContent = skip ? "" : prefix + counters.join(".");
    }
  }

  document.addEventListener("input", (event) => {
    if (event.target.matches(".sbl-shove")) previewShove(event.target);
  });

  // Remember Shift while shoving with the mouse (it is sent as only=1).
  document.addEventListener("pointerdown", (event) => {
    if (!event.target.matches(".sbl-shove")) return;
    setOnly(event.target.closest(ROW), event.shiftKey);
  });

  function setOnly(row, on) {
    const field = document.getElementById(`${row.id}-only`);
    if (field) field.value = on ? "1" : "";
  }

  function shoveBy(row, step, only) {
    const range = row.querySelector(".sbl-shove");
    if (!range) return;
    setOnly(row, only);
    range.value = Number(range.value) + step;
    range.dispatchEvent(new Event("input", { bubbles: true }));
    range.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // ---------------------------------------------------------------- keyboard
  // The record the user is working in: the focused one, else the one clicked last.
  let currentRow = null;
  document.addEventListener("pointerdown", (event) => {
    const row = event.target.closest?.(ROW);
    if (row) currentRow = row.id;
  }, true);
  const rowFor = (event) =>
    event.target.closest?.(ROW) ||
    (currentRow && !event.target.closest?.("input, select, textarea, dialog") ? document.getElementById(currentRow) : null);
  const dialogOpen = () => Boolean(document.querySelector("dialog.sbl-dialog[open]"));

  // ---- moving between records, as in a spreadsheet
  // ↑/↓ (and Enter/Shift+Enter, PageUp/PageDown, Ctrl+Home/End) go to another record,
  // in the same column. A column the record does not show is remembered: the next
  // record that has it gets the focus there again.
  const nav = { column: null, landed: null, autoSelected: null };

  const columnOf = (element) => {
    const cell = element?.closest?.(".sbl-cell");
    return cell ? [...cell.classList].find((c) => c.startsWith("col-")) || null : null;
  };

  const usable = (element) =>
    element && !element.disabled && element.type !== "hidden" &&
    element.getClientRects().length > 0 && getComputedStyle(element).visibility !== "hidden";

  /** The element in ``row`` that matches ``from`` (focused in another record). */
  function counterpart(row, from) {
    const column = (nav.landed === from && nav.column) || columnOf(from);
    if (column) {
      const input = row.querySelector(`.sbl-cell.${CSS.escape(column)}:not(.is-hidden) .sbl-input`);
      if (usable(input)) return input;
      return row;
    }
    if (!from || from === from.closest(ROW)) return row;
    if (from.matches(".sbl-shove")) return row.querySelector(".sbl-shove") || row;
    if (from.closest(".sbl-typecell")) { const b = row.querySelector("button.sbl-type"); return usable(b) ? b : row; }
    if (from.closest(".sbl-num")) { const b = row.querySelector("button.sbl-twisty"); return usable(b) ? b : row; }
    return row;
  }

  /** The part of the screen where a record of ``list`` can be seen. */
  function scrollsItself(list) {
    return list.scrollHeight > list.clientHeight + 1 && getComputedStyle(list).overflowY !== "visible";
  }

  /** Scroll the list (and the page) just enough to show ``row``, below the sticky header. */
  function reveal(list, row) {
    if (scrollsItself(list)) {
      const box = list.getBoundingClientRect();
      const head = list.querySelector(".sbl-head")?.getBoundingClientRect();
      const foot = list.querySelector(".sbl-foot")?.getBoundingClientRect();
      const top = Math.max(box.top, head ? head.bottom : box.top);
      const bottom = Math.min(box.bottom, foot ? foot.top : box.bottom);
      const r = row.getBoundingClientRect();
      if (r.top < top) list.scrollTop -= top - r.top;
      else if (r.bottom > bottom) list.scrollTop += r.bottom - bottom;
    }
    const r = row.getBoundingClientRect();
    if (r.top < 0) window.scrollBy(0, r.top);
    else if (r.bottom > window.innerHeight) window.scrollBy(0, r.bottom - window.innerHeight);
  }

  /** At the first or last record: pressing on scrolls on, one record at a time. */
  function scrollOn(list, row, direction) {
    const step = row.getBoundingClientRect().height || 24;
    if (scrollsItself(list)) {
      const before = list.scrollTop;
      list.scrollTop += direction * step;
      if (list.scrollTop !== before) return;
    }
    window.scrollBy(0, direction * step);
  }

  function focusIn(list, row, element) {
    element.focus({ preventScroll: true });
    nav.autoSelected = null;
    if (element.matches("input[type=text], input[type=number], input:not([type])")) {
      element.select?.();
      nav.autoSelected = element;   // selected by us, not by the user (see Ctrl+C)
    }
    else if (element.matches("textarea")) element.setSelectionRange(element.value.length, element.value.length);
    reveal(list, row);
  }

  /** Records that fit in the visible part of the list (or the window), minus one. */
  function pageSize(list, row) {
    const height = scrollsItself(list) ? list.clientHeight : window.innerHeight;
    return Math.max(1, Math.floor(height / (row.getBoundingClientRect().height || 24)) - 1);
  }

  /** Go from ``row`` to another record: ``by`` records further, or the first/last one. */
  function goTo(list, row, from, { by = 0, to = null } = {}) {
    const rows = rowsOf(list);
    const at = rows.indexOf(row);
    let index = to === "first" ? 0 : to === "last" ? rows.length - 1 : at + by;
    index = Math.max(0, Math.min(rows.length - 1, index));
    clearSelection(list);
    if (index === at) {
      if (by) scrollOn(list, row, Math.sign(by));
      return;
    }
    const column = (nav.landed === from && nav.column) || columnOf(from);
    const target = rows[index];
    const element = counterpart(target, from);
    focusIn(list, target, element);
    nav.column = column;
    nav.landed = element;
  }

  // ---- selecting with Shift: from the anchor (the record you were in) to the head.
  const ranges = new Map();   // list id -> { anchor, head } (record pks)

  function startRange(list, row) {
    ranges.set(list.id, { anchor: row.dataset.pk, head: row.dataset.pk });
  }

  function clearSelection(list) {
    selectionOf(list).clear();
    applySelection(list);
  }

  function selectRange(list, anchorPk, headPk) {
    const rows = rowsOf(list);
    let a = rows.findIndex((r) => r.dataset.pk === anchorPk);
    const h = rows.findIndex((r) => r.dataset.pk === headPk);
    if (a < 0) a = h;
    const [from, to] = a <= h ? [a, h] : [h, a];
    selections.set(list.id, new Set(rows.slice(from, to + 1).map((r) => r.dataset.pk)));
    ranges.set(list.id, { anchor: rows[a].dataset.pk, head: headPk });
    applySelection(list);
  }

  /** Shift+↑ / Shift+↓: move the head of the selection one record. */
  function extendBy(list, row, step) {
    const rows = rowsOf(list);
    let range = ranges.get(list.id);
    if (!range || range.head !== row.dataset.pk || !rows.some((r) => r.dataset.pk === range.anchor)) {
      range = { anchor: row.dataset.pk, head: row.dataset.pk };
    }
    const at = rows.indexOf(row);
    const index = Math.max(0, Math.min(rows.length - 1, at + step));
    selectRange(list, range.anchor, rows[index].dataset.pk);
    if (index === at) scrollOn(list, row, step);
    // The focus goes to the record itself, so Ctrl+C/X/V, Delete, … work on the selection.
    rows[index].focus({ preventScroll: true });
    reveal(list, rows[index]);
  }

  // A record that gets the focus (Tab, a click, …) becomes the new anchor; Shift+arrows
  // and Shift+click move the focus themselves and keep the anchor.
  let keepAnchor = false;
  document.addEventListener("focusin", (event) => {
    const row = event.target.closest?.(ROW);
    const list = row?.closest(LIST);
    if (!list || keepAnchor) return;
    if (ranges.get(list.id)?.head !== row.dataset.pk) startRange(list, row);
  });

  // ---- Escape in a field: first the typed text goes back, then the selection.
  const originals = new WeakMap();
  const valueOf = (input) => (input.type === "checkbox" ? input.checked : input.value);
  document.addEventListener("focusin", (event) => {
    if (event.target.matches?.(".sbl-input")) originals.set(event.target, valueOf(event.target));
  });

  function revert(input) {
    if (!originals.has(input) || valueOf(input) === originals.get(input)) return false;
    if (input.type === "checkbox") input.checked = originals.get(input);
    else input.value = originals.get(input);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    // A choice list or check box saves at once: save the old value again.
    if (input.matches("select, input[type=checkbox]")) input.dispatchEvent(new Event("change", { bubbles: true }));
    else input.select?.();
    return true;
  }

  // ---- text with more lines: ↑/↓ first move through its lines, and only on the
  // first/last line go to another record. Ctrl+Enter (Cmd+Enter) starts a new line.
  function onEdgeLine(area, direction) {
    if (area.selectionStart !== area.selectionEnd) return false;
    const text = area.value;
    return direction < 0
      ? text.lastIndexOf("\n", area.selectionStart - 1) < 0
      : text.indexOf("\n", area.selectionStart) < 0;
  }

  // ---- Ctrl+↓ / Ctrl+↑ (Cmd on a Mac): next / previous record type.
  function changeType(row, direction) {
    if (!row.querySelector("button.sbl-type")) return;
    whenSaved(row.closest(LIST), () => {
      const button = document.getElementById(row.id)?.querySelector("button.sbl-type");
      if (!button) return;
      if (direction > 0) { button.click(); return; }
      const vals = button.getAttribute("hx-vals");
      button.setAttribute("hx-vals", JSON.stringify({ type: button.dataset.previousType }));
      try { button.click(); } finally { button.setAttribute("hx-vals", vals); }
    });
  }

  /** Text the user selected in a field (not the text we selected when arriving). */
  function hasTextSelection(input) {
    if (input === nav.autoSelected) return false;
    try {
      return input.selectionStart !== null && input.selectionStart !== input.selectionEnd;
    } catch (e) {
      return false;   // fields without a text selection (number, choice list, check box)
    }
  }

  function newLine(area) {
    area.focus();
    if (!document.execCommand?.("insertText", false, "\n")) {
      area.setRangeText("\n", area.selectionStart, area.selectionEnd, "end");
      area.dispatchEvent(new Event("input", { bubbles: true }));
    }
  }

  document.addEventListener("keydown", (event) => {
    if (event.isComposing || event.defaultPrevented) return;
    const target = event.target;
    const inRow = target.closest?.(ROW);
    const list = inRow?.closest(LIST);

    if (event.key === "Escape") {
      if (dialogOpen()) return;
      if (target.matches?.(".sbl-input") && revert(target)) {
        event.preventDefault();
        return;
      }
      for (const l of document.querySelectorAll(LIST)) clearSelection(l);
      ranges.clear();
      // Nothing typed: leave the field for the record itself, so Ctrl+V pastes records.
      if (inRow && target !== inRow && target.matches?.(".sbl-input, .sbl-shove, button")) {
        inRow.focus({ preventScroll: true });
        event.preventDefault();
      }
      return;
    }
    const row = rowFor(event);
    if (!row || dialogOpen()) return;

    const ctrl = event.ctrlKey || event.metaKey;   // Cmd on a Mac
    const plain = !event.ctrlKey && !event.metaKey && !event.altKey;
    const key = event.key;
    const keyLower = key.toLowerCase();
    if (target === nav.autoSelected && !["Shift", "Control", "Meta", "Alt"].includes(key) &&
        !(ctrl && (keyLower === "c" || keyLower === "x"))) {
      nav.autoSelected = null;
    }

    // Shove: Ctrl+←/→ or Alt+←/→ (Option on a Mac), Shift = without what is under it.
    // Not Cmd: on a Mac Cmd+←/→ keeps going to the start/end of the line.
    if ((key === "ArrowRight" || key === "ArrowLeft") && (event.ctrlKey || event.altKey) && !event.metaKey) {
      shoveBy(row, key === "ArrowRight" ? 1 : -1, event.shiftKey);
      event.preventDefault();
      return;
    }
    if (target.matches(".sbl-shove") && (key === "ArrowRight" || key === "ArrowLeft")) {
      setOnly(row, event.shiftKey);   // native range keys shove; Shift = without children
      return;
    }
    if (event.altKey && !ctrl) {
      if (key.toLowerCase() === "t" || event.code === "KeyT") {
        row.querySelector(".sbl-type")?.click();
        event.preventDefault();
      } else if (key === "Enter") {
        openEditor(row);
        event.preventDefault();
      }
      return;    // Alt+↑/↓: move the record (structure keys below)
    }

    // From here on only keys pressed inside a record of a list.
    if (!list) return;

    if (key === "ArrowUp" || key === "ArrowDown") {
      const step = key === "ArrowDown" ? 1 : -1;
      if (ctrl && !event.altKey && !event.shiftKey) {
        if (isEditing(list)) { changeType(inRow, step); event.preventDefault(); }
        return;
      }
      if (!plain) return;
      if (!event.shiftKey && target.matches("textarea") && !onEdgeLine(target, step)) return;  // a line up/down
      event.preventDefault();   // no spinning numbers, no other choice, no shoving
      if (event.shiftKey) extendBy(list, inRow, step);
      else goTo(list, inRow, target, { by: step });
    } else if ((key === "PageDown" || key === "PageUp") && plain && !event.shiftKey) {
      event.preventDefault();
      goTo(list, inRow, target, { by: (key === "PageDown" ? 1 : -1) * pageSize(list, inRow) });
    } else if ((key === "Home" || key === "End") && ctrl && !event.altKey && !event.shiftKey) {
      event.preventDefault();
      goTo(list, inRow, target, { to: key === "Home" ? "first" : "last" });
    } else if (key === "Enter") {
      // Enter saves the field and goes to the next record, Shift+Enter to the previous one.
      // On a button (record type, expand/collapse) Enter keeps pressing that button.
      if (ctrl && !event.altKey && !event.shiftKey && target.matches("textarea")) {
        newLine(target);
        event.preventDefault();
      } else if (plain && (target === inRow || target.matches(".sbl-input"))) {
        event.preventDefault();
        goTo(list, inRow, target, { by: event.shiftKey ? -1 : 1 });
      }
    } else if (ctrl && !event.altKey && !event.shiftKey && (keyLower === "c" || keyLower === "x") &&
               target.matches(".sbl-input") && isEditing(list) && !hasTextSelection(target)) {
      // Ctrl+C / Ctrl+X in a field without selected text: the whole record (or the selection).
      event.preventDefault();
      run(keyLower === "c" ? "copy" : "cut", list, inRow);
    } else if (key === "F4" && plain && !event.shiftKey && target.matches("select")) {
      // Opens a choice list (Alt+↓ moves the record).
      try { target.showPicker(); } catch (e) { /* not supported: Space still opens it */ }
      event.preventDefault();
    }
  });

  // Shift+click in another record, on any part of it (field, button, number, grip):
  // select from the anchor to there. The click does nothing else there (no text
  // selection, no check box, no record type). Inside the record you are in, Shift+click
  // keeps selecting text; Shift+dragging the grip still shoves only that record.
  let shiftClick = null;   // { list, row, grip value } between pointerdown and click
  window.addEventListener("pointerdown", (event) => {
    shiftClick = null;
    const row = event.target.closest?.(ROW);
    const list = row?.closest(LIST);
    if (!list || event.button !== 0) return;
    if (!event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) {
      if (!event.shiftKey) startRange(list, row);
      return;
    }
    const focusedRow = document.activeElement?.closest?.(ROW);
    const grip = event.target.matches(".sbl-shove");
    const sameRecord = focusedRow === row;
    if (sameRecord && !grip && !event.target.closest(".sbl-num")) return;   // text selection
    if (sameRecord && event.target.closest("button")) return;
    if (!ranges.has(list.id) || !list.querySelector(`${ROW}[data-pk="${ranges.get(list.id).anchor}"]`)) {
      startRange(list, focusedRow && focusedRow.closest(LIST) === list ? focusedRow : row);
    }
    shiftClick = { list, row, grip: grip ? event.target.value : null };
    keepAnchor = true;
    setTimeout(() => { keepAnchor = false; }, 0);
  }, true);

  window.addEventListener("mousedown", (event) => {
    // No focus, no text selection, no opening choice list in that record.
    if (shiftClick && shiftClick.grip === null) event.preventDefault();
  }, true);

  window.addEventListener("click", (event) => {
    const pending = shiftClick;
    shiftClick = null;
    if (!pending || !event.shiftKey) return;
    const { list, row } = pending;
    if (pending.grip !== null && event.target.value !== pending.grip) return;   // it was a shove
    event.preventDefault();
    event.stopPropagation();   // the button's own action (htmx) does not run
    setOnly(row, false);
    selectRange(list, ranges.get(list.id)?.anchor || row.dataset.pk, row.dataset.pk);
    keepAnchor = true;
    row.focus({ preventScroll: true });
    keepAnchor = false;
  }, true);

  // Keep focus in the same record (and column) after the list is re-rendered.
  let focusAfterSwap = null;
  let focusAfterDelete = null;   // { list id, pk }: where the focus goes after deleting
  const undoOn = (list) => list?.dataset.undo !== "off";
  let focusRecord = null;   // { list id, pk, element }: when the id changed (record type)
  const scrollAfterSwap = new Map(); // list id -> scrollTop
  document.addEventListener("htmx:beforeRequest", () => {
    const active = document.activeElement;
    focusAfterSwap = active && active.id && active.closest(LIST) ? active.id : null;
    const row = active?.closest?.(ROW);
    focusRecord = row ? { list: row.closest(LIST)?.id, pk: row.dataset.pk, element: active } : null;
  });
  document.addEventListener("htmx:beforeSwap", (event) => {
    const target = event.detail.target;
    if (target?.matches?.(LIST)) scrollAfterSwap.set(target.id, target.scrollTop);
  });
  // Put the scroll position back right after the swap, before the browser paints:
  // otherwise the new list shows at the top for a moment (a flicker) until afterSettle.
  // Only lists that were swapped themselves; nothing else on the page is touched.
  document.addEventListener("htmx:afterSwap", () => {
    for (const [id, top] of scrollAfterSwap) {
      const list = document.getElementById(id);
      if (list) list.scrollTop = top;
    }
  });

  // ---------------------------------------------------------------- save first, then act
  // A field is saved when it is left ("change"). An action that renders the list again
  // (insert, shove, move, …) would throw away text that is still being typed, or is on its
  // way to the server. So every action first saves that text and waits for the answer.
  const saving = new Map();    // xhr -> { list: id, element }: fields on their way
  const fieldQueue = [];       // { list: id, element, issue }: fields waiting for their turn
  const waiters = [];          // { list: id, failed, done }: actions waiting for the fields
  const unsent = new Set();    // fields that never reached the server (no connection)
  const isSaving = (id) => [...saving.values(), ...fieldQueue].some((entry) => entry.list === id);
  const inList = (element) => element?.matches?.(".sbl-input") && element.closest(LIST);
  const isTyped = (input) => originals.has(input) && valueOf(input) !== originals.get(input);

  /** Save the text being typed now: leaving the field makes the browser send "change". */
  function commitTyping(list) {
    for (const input of [...unsent]) {
      if (input.isConnected && input.closest(LIST) !== list) continue;
      unsent.delete(input);
      if (input.isConnected) input.dispatchEvent(new Event("change", { bubbles: true }));
    }
    const active = document.activeElement;
    if (inList(active) !== list || !isTyped(active)) return;
    let changed = false;
    active.addEventListener("change", () => { changed = true; }, { once: true });
    keepAnchor = true;
    active.blur();
    // No event for text that a script or an extension filled in.
    if (!changed) active.dispatchEvent(new Event("change", { bubbles: true }));
    if (active.isConnected) active.focus({ preventScroll: true });
    keepAnchor = false;
  }

  /** A value the server refused, not yet pointed out: show why, and go to that field. */
  function refused(list) {
    // Not .has-error: right after a swap htmx keeps the old class for a moment.
    const cell = list.querySelector(".sbl-cell[data-error]:not([data-warned])");
    if (!cell) return false;
    list.querySelectorAll(".sbl-cell[data-error]").forEach((c) => { c.dataset.warned = ""; });
    if (cell.dataset.error) toast(cell.dataset.error, null, list);   // (the title may be in use as a tooltip)
    cell.querySelector(".sbl-input")?.focus();
    return true;
  }

  /** Run ``action(list)`` once everything typed in the list is saved. When that fails,
   *  ``cancel()`` runs instead and the text stays; after a refused value (say, a negative
   *  quantity) a second try goes ahead. ``force``: a refused value is no obstacle. */
  function whenSaved(list, action, { force = false, cancel = null } = {}) {
    commitTyping(list);
    const finish = (saved) => {
      const now = document.getElementById(list.id);   // the list may have been rendered again
      if (saved && now && (force || !refused(now))) action(now);
      else cancel?.();
    };
    if (isSaving(list.id)) waiters.push({ list: list.id, failed: false, done: finish });
    else finish(true);
  }

  /** Send the next waiting field; when there is none, run the actions that waited. */
  function drain(id) {
    while (![...saving.values()].some((entry) => entry.list === id)) {
      const next = fieldQueue.findIndex((entry) => entry.list === id);
      if (next < 0) break;
      const [{ element, issue }] = fieldQueue.splice(next, 1);
      if (element.isConnected) issue();
    }
    if (isSaving(id)) return;
    for (const waiter of waiters.filter((w) => w.list === id)) {
      waiters.splice(waiters.indexOf(waiter), 1);
      waiter.done(!waiter.failed);
    }
  }

  document.addEventListener("htmx:beforeSend", (event) => {
    const element = event.detail.elt;
    const list = inList(element);
    if (list) saving.set(event.detail.xhr, { list: list.id, element });
  });
  document.addEventListener("htmx:afterRequest", (event) => {
    const { xhr } = event.detail;
    const entry = saving.get(xhr);
    if (!entry) return;
    saving.delete(xhr);
    if (xhr.status === 0) unsent.add(entry.element);
    if ((xhr.status < 200 || xhr.status >= 300) && xhr.status !== 422) {   // 422: see refused()
      waiters.forEach((w) => { if (w.list === entry.list) w.failed = true; });
    }
    setTimeout(() => drain(entry.list), 0);   // after htmx has sent what it had queued itself
  });

  // The requests htmx sends for the elements of a record.
  document.addEventListener("htmx:confirm", (event) => {
    const { elt: element, issueRequest } = event.detail;
    const list = element.closest?.(LIST);
    if (!list || element === list) return;
    const issue = () => issueRequest(true);
    if (element.matches(".sbl-input")) {
      // One field at a time: each sends the version that the one before it returned.
      if (!isSaving(list.id)) return;
      event.preventDefault();
      if (!fieldQueue.some((entry) => entry.element === element)) fieldQueue.push({ list: list.id, element, issue });
      return;
    }
    event.preventDefault();
    whenSaved(list, issue, {
      cancel: () => {
        if (!element.matches(".sbl-shove") || !element.isConnected) return;
        element.value = levelOf(element.closest(ROW));   // undo the preview
        previewShove(element);
      },
    });
  });

  // Typed on while the action itself was on its way: put it back in the new list.
  let typedOn = null;   // { list id, pk, column, value }
  document.addEventListener("htmx:beforeSwap", (event) => {
    const { target, requestConfig } = event.detail;
    const active = document.activeElement;
    if (!target?.matches?.(LIST) || inList(active) !== target || requestConfig?.verb === "get") return;
    if (active.matches("select, [type=checkbox], [type=radio]") || !isTyped(active)) return;
    typedOn = { list: target.id, pk: active.closest(ROW).dataset.pk, column: columnOf(active), value: active.value };
  });

  function restoreTyped() {
    if (!typedOn) return;
    const { list, pk, column, value } = typedOn;
    typedOn = null;
    const row = document.getElementById(list)?.querySelector(`${ROW}[data-pk="${pk}"]`);
    const input = column && row?.querySelector(`.sbl-cell.${CSS.escape(column)} .sbl-input`);
    if (!input || input.value === value) return;
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    if (originals.has(input)) originals.set(input, value);
  }

  // Keys pressed after Insert, before the new record is there, belong to that record.
  let typeAhead = null;   // the keys, while a record is being inserted
  window.addEventListener("keydown", (event) => {
    if (!typeAhead || event.isComposing) return;
    if (event.target !== document.body && !event.target.closest?.(LIST)) return;
    const altGraph = event.getModifierState("AltGraph");
    if (event.metaKey || ((event.ctrlKey || event.altKey) && !altGraph)) return;
    if (event.key === "Backspace") {
      if (typeAhead.length && typeAhead[typeAhead.length - 1] !== "Insert") typeAhead.pop();
    } else if (event.key.length === 1 || isInsert(event)) {
      if (!(isInsert(event) && event.repeat)) typeAhead.push(event.key);
    } else return;
    event.preventDefault();
    event.stopImmediatePropagation();
  }, true);

  /** The new record has the focus: type what was pressed in the meantime. */
  function replayKeys(list, row) {
    const keys = typeAhead || [];
    typeAhead = null;
    const stop = keys.indexOf("Insert");
    const text = (stop < 0 ? keys : keys.slice(0, stop)).join("");
    if (text) document.execCommand("insertText", false, text);
    if (stop >= 0) insert(list, row, "after", keys.slice(stop + 1));
  }

  function insert(list, row, place, keys = []) {
    if (!window.htmx) return;
    const mine = typeAhead = keys;
    const giveUp = () => { if (typeAhead === mine) typeAhead = null; };
    whenSaved(list, (now) => {
      // Normally replayKeys() ends it; this is for a request that failed.
      post(now, "insert/", { target: row?.dataset.pk || "", place }).catch(() => {}).then(() => setTimeout(giveUp, 200));
    }, { cancel: giveUp });
  }

  // ---------------------------------------------------------------- popup editor
  function dialogFor(list) {
    const id = `${list.id}-dialog`;
    let dialog = document.getElementById(id);
    if (!dialog) {
      dialog = document.createElement("dialog");
      dialog.id = id;
      dialog.className = "sbl-dialog";
      dialog.dataset.list = list.id;
      dialog.setAttribute("hx-headers", list.getAttribute("hx-headers") || "{}");
      dialog.innerHTML = '<div class="sbl-dialog-body"></div>';
      document.body.append(dialog);
      dialog.addEventListener("click", (event) => {
        if (event.target.closest("[data-sbl-close]") || event.target === dialog) dialog.close();
      });
      if (window.htmx) htmx.process(dialog);
    }
    return dialog;
  }

  function openDialog(list, path) {
    if (!window.htmx) return;
    const dialog = skin(dialogFor(list), list);
    const body = dialog.querySelector(".sbl-dialog-body");
    htmx.ajax("GET", `${list.dataset.url}${path}`, { target: body, swap: "innerHTML" })
      .then(() => {
        dialog.showModal();
        body.querySelector("input:not([type=hidden]), select, textarea")?.focus();
      });
  }

  function openEditor(row) {
    const list = row.closest(LIST);
    if (!list.classList.contains("is-editing")) return;
    whenSaved(list, (now) => openDialog(now, `${row.dataset.pk}/edit/`), { force: true });
  }

  document.addEventListener("dblclick", (event) => {
    const row = event.target.closest(ROW);
    if (!row || event.target.closest(".sbl-shove, .sbl-type, .sbl-twisty")) return;
    window.getSelection?.()?.removeAllRanges();
    openEditor(row);
  });

  document.addEventListener("sbl:closeDialog", () => {
    document.querySelectorAll("dialog.sbl-dialog[open]").forEach((d) => d.close());
  });

  // ---------------------------------------------------------------- after swaps
  document.addEventListener("htmx:afterSettle", () => {
    let inserted = null;
    for (const list of document.querySelectorAll(LIST)) {
      // The menu is cloned from the list's template: rebuild it next time,
      // its texts may have changed (language setting).
      menus.get(list.id)?.remove();
      menus.delete(list.id);
      // State the server put in the HTML after a structural change.
      if (list.dataset.select !== undefined) {
        selections.set(list.id, new Set(list.dataset.select.split(",").filter(Boolean)));
        delete list.dataset.select;
      }
      if (list.dataset.deleted !== undefined) {
        selectionOf(list).clear();
        const id = list.id;
        toast(t(list, "deleted", { n: list.dataset.deleted }), undoOn(list) ? {
          label: t(list, "undo"), run: () => actions.undo(document.getElementById(id)),
        } : null, list);
        delete list.dataset.deleted;
        if (focusAfterDelete?.list === list.id) {
          const target = (focusAfterDelete.pk && list.querySelector(`${ROW}[data-pk="${focusAfterDelete.pk}"]`)) ||
            list.querySelector(ROW) || list.querySelector(".sbl-empty");
          if (target) {
            target.focus({ preventScroll: true });
            if (target.matches(ROW)) reveal(list, target);
          }
          focusAfterSwap = null;
          focusRecord = null;
        }
        focusAfterDelete = null;
      }
      if (list.dataset.message) {
        toast(list.dataset.message, null, list);
        delete list.dataset.message;
      }
      const fresh = list.querySelector("[data-autofocus]");
      if (fresh) {
        const column = fresh.dataset.autofocus;   // ShoveboxConfig.insert_focus
        fresh.removeAttribute("data-autofocus");
        const wanted = column && fresh.querySelector(`.sbl-cell.${CSS.escape(`col-${column}`)} .sbl-input`);
        const field = usable(wanted) ? wanted : [...fresh.querySelectorAll(".sbl-input")].find(usable);
        (field || fresh).focus({ preventScroll: true });
        scrollAfterSwap.delete(list.id);          // show the new record, not the old position
        reveal(list, fresh);
        focusAfterSwap = null;
        focusRecord = null;
        inserted = { list, row: fresh };
      }
    }
    document.querySelectorAll(LIST).forEach(applySelection);
    for (const [id, top] of scrollAfterSwap) {
      const list = document.getElementById(id);
      if (list) list.scrollTop = top;
    }
    scrollAfterSwap.clear();
    if (focusAfterSwap || focusRecord) {
      let element = focusAfterSwap && document.getElementById(focusAfterSwap);
      if (!element && focusRecord) {
        // The id of the fields contains the record type: find the same column again.
        const row = document.getElementById(focusRecord.list)?.querySelector(`${ROW}[data-pk="${focusRecord.pk}"]`);
        if (row) element = counterpart(row, focusRecord.element);
      }
      if (element && element !== document.activeElement) element.focus({ preventScroll: true });
      focusAfterSwap = null;
      focusRecord = null;
    }
    restoreTyped();
    if (inserted) replayKeys(inserted.list, inserted.row);
  });

  document.addEventListener("htmx:afterRequest", (event) => {
    const element = event.detail.elt;
    if (event.detail.successful && element.matches?.(".sbl-input")) {
      const cell = element.closest(".sbl-cell");
      if (cell?.classList.contains("has-error")) {
        cell.classList.remove("has-error");
        delete cell.dataset.error;
        delete cell.dataset.warned;
        cell.removeAttribute("title");
      }
    }
  });

  // ---------------------------------------------------------------- conflicts and errors
  function listOf(element) {
    const dialog = element.closest?.("dialog.sbl-dialog");
    if (dialog) return document.getElementById(dialog.dataset.list);
    return element.closest?.(LIST);
  }

  function reload(list) {
    if (list && window.htmx) htmx.ajax("GET", list.dataset.url, { target: `#${list.id}`, swap: "outerHTML" });
  }

  function toast(message, action = null, list = null) {
    document.querySelectorAll(".sbl-toast").forEach((old) => old.remove());
    const note = document.createElement("div");
    note.className = "sbl-toast";
    note.setAttribute("role", "status");
    note.textContent = message;
    if (action) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = action.label;
      button.addEventListener("click", () => { note.remove(); action.run(); });
      note.append(button);
    }
    skin(note, list);
    document.body.append(note);
    setTimeout(() => note.remove(), action ? 8000 : 5000);
  }

  document.addEventListener("htmx:responseError", (event) => {
    const xhr = event.detail.xhr;
    const list = listOf(event.detail.elt);
    if (!list) return;
    if (xhr.status === 409) {
      document.querySelectorAll("dialog.sbl-dialog[open]").forEach((d) => d.close());
      toast(xhr.responseText || t(list, "conflict"), null, list);
      reload(list);
    } else if (xhr.status === 400 && xhr.responseText && xhr.responseText.length < 200) {
      toast(xhr.responseText, null, list);
    } else {
      toast(t(list, "couldNotSave", { status: xhr.status }), null, list);
      reload(list);
    }
  });

  document.addEventListener("htmx:sendError", (event) => {
    const list = listOf(event.detail.elt);
    if (list) toast(t(list, "noConnection"), null, list);
  });

  // ================================================================ phase 3: structure

  const isEditing = (list) => list?.classList.contains("is-editing");
  const rowsOf = (list) => [...list.querySelectorAll(`${ROW}:not(.sbl-ghost)`)];   // not the copy at the pointer

  /** The records an action works on: the selection, else the record given. */
  function idsFor(list, row) {
    const selected = selectionOf(list);
    if (selected.size) return [...selected];
    return row ? [row.dataset.pk] : [];
  }

  function post(list, path, values) {
    if (!window.htmx) return Promise.resolve();
    return htmx.ajax("POST", `${list.dataset.url}${path}`, {
      source: list, target: `#${list.id}`, swap: "outerHTML", values,
    });
  }

  const actions = {
    insert: (list, row) => insert(list, row, "after"),
    "insert-before": (list, row) => insert(list, row, "before"),
    copy: (list, row) => clip(list, row, "copy"),
    cut: (list, row) => clip(list, row, "cut"),
    "paste-before": (list, row) => post(list, "paste/", { target: row?.dataset.pk || "", place: "before" }),
    "paste-after": (list, row) => post(list, "paste/", { target: row?.dataset.pk || "", place: "after" }),
    delete: (list, row) => {
      const ids = idsFor(list, row);
      if (!ids.length) return;
      const question = ids.length === 1
        ? t(list, "confirmDeleteOne")
        : t(list, "confirmDeleteMany", { n: ids.length });
      if (window.confirm(question)) {
        // As in a spreadsheet: afterwards the focus goes to the record after the
        // (topmost) deleted one, else to the one before; in an empty list to its message.
        const rows = rowsOf(list);
        const gone = new Set(ids);
        const first = rows.findIndex((r) => gone.has(r.dataset.pk));
        const next = rows.slice(first + 1).find((r) => !gone.has(r.dataset.pk)) ||
          rows.slice(0, Math.max(first, 0)).reverse().find((r) => !gone.has(r.dataset.pk));
        focusAfterDelete = { list: list.id, pk: next?.dataset.pk ?? null };
        post(list, "delete/", { ids: ids.join(",") });
      }
    },
    edit: (list, row) => row && openEditor(row),
    "select-all": (list) => { selections.set(list.id, new Set(rowsOf(list).map((r) => r.dataset.pk))); applySelection(list); },
    "select-invert": (list) => {
      const selected = selectionOf(list);
      selections.set(list.id, new Set(rowsOf(list).map((r) => r.dataset.pk).filter((pk) => !selected.has(pk))));
      applySelection(list);
    },
    "select-none": (list) => { selectionOf(list).clear(); applySelection(list); },
    undo: (list) => post(list, "undo/", {}),
    redo: (list) => post(list, "redo/", {}),
    "collapse-all": (list) => post(list, "toggle-all/", { collapsed: "1" }),
    "expand-all": (list) => post(list, "toggle-all/", { collapsed: "0" }),
    collapse: (list, row) => row?.matches("[aria-expanded=true]") && post(list, `${row.dataset.pk}/toggle/`, { collapsed: "1" }),
    expand: (list, row) => row?.matches("[aria-expanded=false]") && post(list, `${row.dataset.pk}/toggle/`, { collapsed: "0" }),
    export: (list) => { window.location.href = `${list.dataset.url}export/`; },
    settings: (list) => openDialog(list, "settings/"),
    // The print page in a new tab; a popup of the app's own first, when it has one.
    print: (list) => {
      if (list.dataset.print === "popup") openDialog(list, "print/?popup=1");
      else window.open(`${list.dataset.url}print/`, "_blank");
    },
    "move-up": (list, row) => moveStep(list, row, -1),
    "move-down": (list, row) => moveStep(list, row, +1),
  };

  // These save by themselves (insert, edit), or change nothing on the screen or the server.
  const NO_SAVE = ["insert", "insert-before", "edit", "select-all", "select-invert", "select-none"];

  /** Every action from the menu or the keyboard: first save what is being typed. */
  function run(action, list, row) {
    if (!actions[action]) return;
    if (NO_SAVE.includes(action)) { actions[action](list, row); return; }
    whenSaved(list, (now) => {
      const current = row && !row.isConnected ? document.getElementById(row.id) : row;
      actions[action](now, current);
    }, { force: ["delete", "undo", "redo"].includes(action) });
  }

  function clip(list, row, op) {
    const ids = idsFor(list, row);
    if (!ids.length) return;
    post(list, "clipboard/", { op, ids: ids.join(",") }).then(() =>
      toast(t(list, op === "cut" ? "cut" : "copied", { n: ids.length }), null, list));
  }

  /** The DOM rows of a record's branch (the record and the deeper ones after it). */
  function branchRows(row) {
    const rows = [row];
    for (const next of rowsAfter(row)) {
      if (levelOf(next) <= levelOf(row)) break;
      rows.push(next);
    }
    return rows;
  }

  /** Alt+↑ / Alt+↓: move the record (or the selection) one place up or down. */
  function moveStep(list, row, direction) {
    const ids = idsFor(list, row);
    if (!ids.length) return;
    const moving = new Set();
    for (const pk of ids) {
      const r = list.querySelector(`${ROW}[data-pk="${pk}"]`);
      if (r) branchRows(r).forEach((b) => moving.add(b));
    }
    const all = rowsOf(list);
    const indices = all.map((r, n) => (moving.has(r) ? n : -1)).filter((n) => n >= 0);
    let target = null;
    if (direction < 0) {
      for (let n = indices[0] - 1; n >= 0; n--) if (!moving.has(all[n])) { target = all[n]; break; }
      if (target) post(list, "move/", { ids: ids.join(","), target: target.dataset.pk, place: "before" });
    } else {
      for (let n = indices[indices.length - 1] + 1; n < all.length; n++) if (!moving.has(all[n])) { target = all[n]; break; }
      if (target) post(list, "move/", { ids: ids.join(","), target: target.dataset.pk, place: "after" });
    }
  }

  // ---------------------------------------------------------------- context menu


  // The menu itself is the template shoveboxlist/menu.html (translatable,
  // overridable), rendered into each list; one menu element per list.
  const menus = new Map();   // list id -> menu element
  let menu = null;           // the open (or last opened) menu
  let menuContext = null;

  function getMenu(list) {
    if (menus.has(list.id) && menus.get(list.id).isConnected) return menus.get(list.id);
    const template = list.querySelector("template.sbl-menu-template");
    if (!template) return null;
    const m = document.createElement("div");
    m.className = "sbl-menu sbl-contextmenu";
    m.dataset.list = list.id;
    m.setAttribute("role", "menu");
    m.hidden = true;
    m.append(template.content.cloneNode(true));
    document.body.append(m);
    menus.set(list.id, m);
    menu = m;
    m.addEventListener("click", (event) => {
      const item = event.target.closest("[data-action]");
      if (!item || item.disabled) return;
      const { list, row } = menuContext;
      closeMenu();
      run(item.dataset.action, list, row);
    });
    m.addEventListener("keydown", (event) => {
      const items = [...m.querySelectorAll("button:not(:disabled)")].filter((b) => b.offsetParent !== null);
      const at = items.indexOf(document.activeElement);
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        const step = event.key === "ArrowDown" ? 1 : -1;
        items[(at + step + items.length) % items.length]?.focus();
        event.preventDefault();
      } else if (event.key === "ArrowRight") {
        document.activeElement.closest(".sbl-sub")?.querySelector(".sbl-submenu button:not(:disabled)")?.focus();
        event.preventDefault();
      } else if (event.key === "ArrowLeft") {
        document.activeElement.closest(".sbl-sub")?.querySelector(":scope > button")?.focus();
        event.preventDefault();
      } else if (event.key === "Escape" || event.key === "Tab") {
        closeMenu(true);
        event.preventDefault();
      }
      event.stopPropagation();
    });
    return m;
  }

  function openMenu(list, row, x, y) {
    closeMenu();
    const m = getMenu(list);
    if (!m) return;
    menu = skin(m, list);
    if (row && !selectionOf(list).has(row.dataset.pk)) {
      // Right-click outside the selection: work on that record only.
      selectionOf(list).clear();
      applySelection(list);
    }
    menuContext = { list, row, focus: document.activeElement };
    // Paste stays enabled: the clipboard may have been filled in another window or
    // browser. When it is empty, the server says so.
    const hasRow = Boolean(row) || selectionOf(list).size > 0;
    for (const button of m.querySelectorAll("button")) {
      button.disabled = button.dataset.needs === "row" && !hasRow;
    }
    m.hidden = false;
    const { innerWidth: w, innerHeight: h } = window;
    const rect = m.getBoundingClientRect();
    m.style.left = `${Math.max(4, Math.min(x, w - rect.width - 4))}px`;
    m.style.top = `${Math.max(4, Math.min(y, h - rect.height - 4))}px`;
    m.classList.toggle("is-flipped", x + rect.width * 2 > w);   // submenus open to the left
    m.querySelector("button:not(:disabled)")?.focus();
  }

  function closeMenu(restoreFocus = false) {
    if (!menu || menu.hidden) return;
    menu.hidden = true;
    if (restoreFocus) menuContext?.focus?.focus?.();
  }

  document.addEventListener("contextmenu", (event) => {
    const list = event.target.closest(LIST);
    if (!isEditing(list) || event.shiftKey) return;   // Shift+right-click: the browser's own menu
    event.preventDefault();
    press = null;   // a long press opens the menu, it does not drag
    const row = event.target.closest(ROW);
    if (row) currentRow = row.id;
    openMenu(list, row, event.clientX, event.clientY);
  });
  document.addEventListener("pointerdown", (event) => {
    if (menu && !menu.hidden && !menu.contains(event.target)) closeMenu();
  });

  let longPress = null;
  document.addEventListener("pointerdown", (event) => {
    if (event.pointerType !== "touch") return;
    const list = event.target.closest(LIST);
    if (!isEditing(list)) return;
    const row = event.target.closest(ROW);
    const { clientX: x, clientY: y } = event;
    clearTimeout(longPress?.timer);
    longPress = {
      x, y,
      timer: setTimeout(() => {
        if (menu && !menu.hidden) return;          // the browser's contextmenu event came first
        if (row) currentRow = row.id;
        openMenu(list, row, x, y);
      }, 600),
    };
  });
  const cancelLongPress = (event) => {
    if (!longPress) return;
    if (event.type === "pointermove" && Math.hypot(event.clientX - longPress.x, event.clientY - longPress.y) < 10) return;
    clearTimeout(longPress.timer);
    longPress = null;
  };
  ["pointermove", "pointerup", "pointercancel"].forEach((type) => document.addEventListener(type, cancelLongPress));
  window.addEventListener("resize", () => closeMenu());
  document.addEventListener("scroll", () => closeMenu(), true);

  // ---------------------------------------------------------------- structure keys
  /** Insert alone. Ctrl+Insert and Shift+Insert keep their Windows meaning in a field
   *  (copy and paste); "insert before" is in the menu. */
  const isInsert = (event) =>
    event.key === "Insert" && !event.shiftKey && !event.ctrlKey && !event.altKey && !event.metaKey;

  /** Nothing has the focus (an empty list has no records to click): the only list on
   *  the page that can be edited, if there is just one. */
  function onlyList(event) {
    if (event.target !== document.body && event.target !== document.documentElement) return null;
    const lists = document.querySelectorAll(`${LIST}.is-editing`);
    return lists.length === 1 ? lists[0] : null;
  }

  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented) return;
    const row = rowFor(event);
    const list = row?.closest(LIST) || event.target.closest?.(LIST) ||
      (isInsert(event) ? onlyList(event) : null);   // only Insert: Ctrl+C etc. stay the page's
    if (!isEditing(list)) return;
    const inText = event.target.matches?.("input[type=text], input[type=number], textarea, select");
    const ctrl = event.ctrlKey || event.metaKey;
    let action = null;
    if (isInsert(event)) action = "insert";
    else if (event.altKey && event.key === "ArrowUp") action = "move-up";
    else if (event.altKey && event.key === "ArrowDown") action = "move-down";
    else if (!inText && ctrl && event.key.toLowerCase() === "c") action = "copy";
    else if (!inText && ctrl && event.key.toLowerCase() === "x") action = "cut";
    else if (!inText && ctrl && event.key.toLowerCase() === "v") action = event.shiftKey ? "paste-before" : "paste-after";
    else if (!inText && ctrl && event.key.toLowerCase() === "a") action = "select-all";
    else if (!inText && event.key === "Delete") action = "delete";
    else if (!inText && ctrl && event.key.toLowerCase() === "z") action = event.shiftKey ? "redo" : "undo";
    else if (!inText && ctrl && event.key.toLowerCase() === "y") action = "redo";
    else if (event.target === row && !event.altKey && event.key === "ArrowLeft") action = "collapse";
    else if (event.target === row && !event.altKey && event.key === "ArrowRight") action = "expand";
    else if ((event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) && row) {
      const r = row.getBoundingClientRect();
      openMenu(list, row, r.left + 40, r.top + r.height);
      event.preventDefault();
      return;
    }
    if (!action) return;
    if ((action === "undo" || action === "redo") && !undoOn(list)) return;   // undo is off: the page's own
    event.preventDefault();
    run(action, list, row);
  });

  // ---------------------------------------------------------------- vertical drag & drop
  // Drag a record up or down by its number or its grip; the selection (or the record)
  // moves with its branches. SortableJS moves the rows on the screen, the server saves
  // the new order and fits the level.
  //
  // The grip also shoves sideways, so there the first direction decides for the whole
  // gesture: a record is only lifted when the pointer leaves a vertical dead zone, and
  // moved more up/down than sideways, before the record was shoved a level.
  const DEAD_ZONE = 0.6;          // on the grip: part of the height of a record
  const NUMBER_DEAD_ZONE = 6;     // on the number, which does not shove (px)
  const sortables = new Map();    // list id -> Sortable
  let press = null;               // pointer down on a number or grip, direction not decided
  let drag = null;                // records being moved
  let dropped = null;             // moved on the screen, not yet confirmed by the server
  let pinned = null;              // { grip, value }: the grip that lifted a record does not shove

  function sortableFor(list) {
    const body = list.querySelector(".sbl-body");
    if (!body || !window.Sortable) return null;
    const known = sortables.get(list.id);
    if (known?.el === body) return known;
    known?.destroy();             // the list has been rendered again
    const sortable = new window.Sortable(body, {
      draggable: ROW,
      handle: ".sbl-num, .sbl-shove",
      direction: "vertical",
      forceFallback: true,        // pointer events: the browser's own drag & drop has no dead zone
      fallbackTolerance: Infinity,   // until the pointermove below lifts the record
      fallbackClass: "sbl-ghost",
      ghostClass: "is-moving",
      animation: 120,
      scrollSensitivity: 50,
      onStart: startDrag,
      onChange: previewMove,
      onEnd: endDrag,
    });
    sortables.set(list.id, sortable);
    return sortable;
  }

  window.addEventListener("pointerdown", (event) => {
    if (drag || !event.isPrimary) return;
    press = null;
    const handle = event.target.closest?.(".sbl-num, .sbl-shove");
    const row = handle?.closest(ROW);
    const list = row?.closest(LIST);
    if (!isEditing(list)) return;
    const sortable = sortableFor(list);
    if (!sortable) return;
    const mayDrag = event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey;
    sortable.option("disabled", !mayDrag);
    sortable.option("fallbackTolerance", Infinity);
    if (!mayDrag) return;
    const grip = handle.matches(".sbl-shove") ? handle : null;
    press = { row, sortable, grip, value: grip?.value, x: event.clientX, y: event.clientY };
  }, true);

  // Runs before SortableJS sees the same movement.
  window.addEventListener("pointermove", (event) => {
    if (!press || !event.isPrimary) return;
    const { row, sortable, grip, value, x, y } = press;
    if (!row.isConnected || (grip && grip.value !== value)) { press = null; return; }   // shoved
    const dx = Math.abs(event.clientX - x);
    const dy = Math.abs(event.clientY - y);
    if (dy < (grip ? DEAD_ZONE * grip.getBoundingClientRect().height : NUMBER_DEAD_ZONE)) return;
    if (grip && dy <= dx) return;
    press = null;
    if (grip) pinned = { grip, value };
    sortable.option("fallbackTolerance", 0);
  }, true);

  for (const type of ["pointerup", "pointercancel"]) {
    window.addEventListener(type, () => {
      press = null;
      setTimeout(() => { if (!drag) pinned = null; }, 0);   // after the grip's own "change"
    }, true);
  }
  for (const type of ["input", "change"]) {
    window.addEventListener(type, (event) => {
      if (event.target !== pinned?.grip) return;
      pinned.grip.value = pinned.value;
      event.stopImmediatePropagation();
    }, true);
  }

  function startDrag(event) {
    hideTip();
    const row = event.item;
    const list = row.closest(LIST);
    const order = rowsOf(list);
    const ids = selectionOf(list).has(row.dataset.pk) ? idsFor(list, row) : [row.dataset.pk];
    const chosen = new Set(ids);
    const moving = new Set(order.filter((r) => chosen.has(r.dataset.pk)).flatMap(branchRows));
    const block = order.filter((r) => moving.has(r));
    drag = { list, body: event.from, row, order, ids, block, gap: null, cancelled: false };
    drag.gap = gapOf(drag);
    const ghost = window.Sortable.ghost;
    if (ghost) {
      ghost.removeAttribute("id");
      ghost.querySelectorAll("[id]").forEach((element) => element.removeAttribute("id"));
      if (block.length > 1) ghost.dataset.count = block.length;
    }
    document.documentElement.classList.add("sbl-dragging");
    // One row stands for all of them; keep it under the pointer when rows above it fold.
    const top = row.getBoundingClientRect().top;
    block.forEach((r) => r.classList.toggle("is-carried", r !== row));
    const shift = row.getBoundingClientRect().top - top;
    if (scrollsItself(list)) list.scrollTop += shift;
  }

  /** The records around the ones being moved: [before, after], null at an end of the list. */
  function gapOf({ list, row, block }) {
    const rows = rowsOf(list).filter((r) => r === row || !block.includes(r));
    const at = rows.indexOf(row);
    return [rows[at - 1] || null, rows[at + 1] || null];
  }

  /** The levels and numbers the records get here (as tree.move_block on the server). */
  function previewMove() {
    if (!drag) return;
    const { list, row, block } = drag;
    const at = block.indexOf(row);
    row.before(...block.slice(0, at));
    row.after(...block.slice(at + 1));
    const [before, after] = gapOf(drag);
    const closed = before?.getAttribute("aria-expanded") === "false";
    const upper = before ? levelOf(before) + (closed ? 0 : 1) : 0;
    const lower = Math.min(after ? levelOf(after) : 0, upper);
    const delta = Math.max(lower, Math.min(levelOf(block[0]), upper)) - levelOf(block[0]);
    const max = Number(list.dataset.maxLevel);
    let previous = before ? levelOf(before) : -1;
    for (const r of block) {
      previous = Math.max(0, Math.min(levelOf(r) + delta, previous + 1, max));
      r.style.setProperty("--level", previous);
    }
    previewNumbers(list);
  }

  function restoreOrder({ list, body, order, row }) {
    if (!body.isConnected) return;
    const focused = body.contains(document.activeElement) ? document.activeElement : row;
    body.append(...order);
    order.forEach((r) => r.style.setProperty("--level", levelOf(r)));
    previewNumbers(list);
    focused.focus({ preventScroll: true });
  }

  function endDrag({ originalEvent }) {
    if (!drag) return;
    const done = drag;
    drag = null;
    const { list, row, block, ids, gap } = done;
    document.documentElement.classList.remove("sbl-dragging");
    block.forEach((r) => r.classList.remove("is-carried"));
    // The click that ends the drag is not a click on ▾ / ▸ or a button. SortableJS does
    // this too, but may then wait for a click that never comes and swallow the next one:
    // the click below, seen by capturing listeners only, ends that.
    const swallow = (event) => { event.preventDefault(); event.stopImmediatePropagation(); };
    const released = () => setTimeout(() => {
      document.removeEventListener("click", swallow, true);
      document.documentElement.dispatchEvent(new MouseEvent("click", { cancelable: true }));
    }, 0);
    document.addEventListener("click", swallow, true);
    if (done.cancelled) window.addEventListener("pointerup", released, { capture: true, once: true });
    else released();

    const [before, after] = gapOf(done);
    const cancelled = done.cancelled || /cancel$/.test(originalEvent?.type || "");
    if (!list.isConnected) return;
    if (cancelled || (before === gap[0] && after === gap[1])) {
      restoreOrder(done);
      return;
    }
    row.focus({ preventScroll: true });
    whenSaved(list, (now) => {
      dropped = done;
      // Before the next record, not after the previous one: that may hide a collapsed branch.
      post(now, "move/", { ids: ids.join(","), target: after?.dataset.pk || "", place: "before" });
    }, { cancel: () => restoreOrder(done) });
  }

  /** Escape, or the list is rendered again under the drag: put the records back. */
  function cancelDrag() {
    if (!drag) return;
    drag.cancelled = true;
    // SortableJS has no method for this: end the drag as the browser would.
    const type = sortables.get(drag.list.id)?.options.supportPointer ? "pointercancel" : "mouseup";
    document.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true }));
  }
  window.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !drag) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    cancelDrag();
  }, true);
  document.addEventListener("htmx:beforeSwap", (event) => {
    if (drag && event.detail.target === drag.list) cancelDrag();
  });
  document.addEventListener("htmx:afterRequest", (event) => {
    if (!dropped || event.detail.elt !== dropped.list) return;
    const moved = dropped;
    dropped = null;
    if (!event.detail.successful) restoreOrder(moved);
  });

  // ================================================================ full width
  // Setting "full width of the window": the list breaks out of its container,
  // whatever the page layout, with a small margin to the window's edges.
  const PAGE_GAP = 8;

  function fitWidth(list) {
    if (!list.classList.contains("is-full")) {
      list.style.removeProperty("width");
      list.style.removeProperty("margin-left");
      return;
    }
    list.style.removeProperty("margin-left");
    list.style.removeProperty("width");
    const left = list.getBoundingClientRect().left;
    const page = document.documentElement.clientWidth;
    list.style.marginLeft = `${PAGE_GAP - left}px`;
    list.style.width = `${page - 2 * PAGE_GAP}px`;
  }
  const fitAll = () => document.querySelectorAll(LIST).forEach(fitWidth);
  document.addEventListener("DOMContentLoaded", fitAll);
  document.addEventListener("htmx:afterSettle", fitAll);
  window.addEventListener("resize", fitAll);

  // ================================================================ adjustable width
  // Setting "adjustable": the user drags the lower-right corner; the width is saved
  // (per user) once the dragging stops. Width changes caused by the window are ignored.
  let windowWidth = window.innerWidth;
  const widthTimers = new Map();
  const widthWatch = new ResizeObserver((entries) => {
    for (const { target: list } of entries) {
      if (!list.classList.contains("is-adjustable") || !list.isConnected) continue;
      if (window.innerWidth !== windowWidth) continue;          // the window, not the user
      const width = Math.round(list.getBoundingClientRect().width);
      if (Math.abs(width - Number(list.dataset.savedWidth || width)) < 3) continue;
      clearTimeout(widthTimers.get(list.id));
      widthTimers.set(list.id, setTimeout(() => {
        list.dataset.savedWidth = width;
        if (window.htmx) {
          htmx.ajax("POST", `${list.dataset.url}settings/width/`, {
            source: list, target: `#${list.id}`, swap: "none", values: { width },
          });
        }
      }, 500));
    }
  });
  function watchWidths() {
    document.querySelectorAll(`${LIST}.is-adjustable`).forEach((list) => {
      if (list.dataset.savedWidth === undefined) {
        list.dataset.savedWidth = Math.round(list.getBoundingClientRect().width);
        widthWatch.observe(list);
      }
    });
  }
  document.addEventListener("DOMContentLoaded", watchWidths);
  document.addEventListener("htmx:afterSettle", watchWidths);
  window.addEventListener("resize", () => {
    clearTimeout(widthTimers.get("window"));
    widthTimers.set("window", setTimeout(() => { windowWidth = window.innerWidth; }, 300));
  });

  // ================================================================ tooltips
  // The browser's own title tooltips are small and ignore the page zoom. Titles in
  // the list, its menu and popup are shown by the page instead, in the list's font.
  const TIPPABLE = `${LIST} [title], .sbl-menu [title], .sbl-dialog [title]`;
  let tip = null;
  let tipTimer = null;
  let tipFor = null;

  function hideTip() {
    clearTimeout(tipTimer);
    if (tip) tip.hidden = true;
    tipFor = null;
  }

  function showTip(element) {
    const text = element.dataset.sblTip;
    if (!text) return;
    if (!tip) {
      tip = document.createElement("div");
      tip.className = "sbl-tip";
      tip.setAttribute("role", "tooltip");
      document.body.append(tip);
    }
    const list = element.closest(LIST) || document.getElementById(element.closest("[data-list]")?.dataset.list);
    skin(tip, list);
    tip.textContent = text;
    tip.hidden = false;
    const box = element.getBoundingClientRect();
    const size = tip.getBoundingClientRect();
    let top = box.bottom + 6;
    if (top + size.height > window.innerHeight - 4) top = box.top - size.height - 6;
    const left = Math.max(4, Math.min(box.left, window.innerWidth - size.width - 4));
    tip.style.top = `${Math.max(4, top)}px`;
    tip.style.left = `${left}px`;
  }

  /** A number that does not fit in its column: its tip shows it in full. */
  function tipForNumber(cell) {
    if (!cell) return;
    if (cell.scrollWidth > cell.clientWidth) cell.dataset.sblTip = cell.querySelector(".sbl-number")?.textContent || "";
    else delete cell.dataset.sblTip;
  }

  document.addEventListener("pointerover", (event) => {
    tipForNumber(event.target.closest?.(`${ROW} .sbl-num`));
    const element = event.target.closest?.(`${TIPPABLE}, [data-sbl-tip]`);
    if (!element || element === tipFor) return;
    if (element.hasAttribute("title")) {
      element.dataset.sblTip = element.getAttribute("title");
      element.removeAttribute("title");        // no native tooltip on top of ours
    }
    hideTip();
    if (event.pointerType === "touch" || drag) return;
    tipFor = element;
    tipTimer = setTimeout(() => showTip(element), 450);
  });
  document.addEventListener("pointerout", (event) => {
    if (tipFor && !tipFor.contains(event.relatedTarget)) hideTip();
  });
  ["pointerdown", "keydown", "scroll", "wheel"].forEach((type) =>
    document.addEventListener(type, hideTip, { capture: true, passive: true }));

  // Public hook (and for your own code).
  window.shoveboxlist = {
    selected: (list) => [...selectionOf(list)],
    reload,
    openEditor,
    actions,
  };
})();
