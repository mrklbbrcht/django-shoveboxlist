/* django-shoveboxlist 2 — the thin client layer.
 *
 * Only what has to react without a round trip lives here:
 *   - shoving: live feedback while the grip (an <input type=range>) moves,
 *     Alt+←/→ from anywhere in a record, Shift = without children;
 *   - selection: Ctrl/Cmd+click, Escape clears; re-applied after every swap;
 *   - the popup editor (<dialog>), opened by double-click or Alt+Enter;
 *   - Alt+T: next record type;
 *   - context menu, vertical drag & drop (grab the number), clipboard keys;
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
    const delta = Number(range.value) - levelOf(row);
    const moveChildren = !only || delta < 0;

    // One pass from top to bottom, as tree.shove_many on the server: every selected
    // record moves by delta, with its branch (always when moving left); a selected
    // record inside a moving branch moves once; the level rule clamps every record.
    let previous = -1;           // level shown for the record above
    let branchFrom = null;       // original level of the branch now moving
    for (const r of list.querySelectorAll(ROW)) {
      const original = levelOf(r);
      let level = original;
      if (branchFrom !== null && original > branchFrom) {
        if (moveChildren) level = original + delta;
      } else {
        branchFrom = null;
        if (together.has(r.dataset.pk)) {
          level = original + delta;
          branchFrom = original;
        }
      }
      level = Math.max(0, Math.min(level, previous + 1, max));
      r.style.setProperty("--level", level);
      const grip = r.querySelector(".sbl-shove");
      if (grip && grip !== range) grip.value = level;   // keep each grip on its record
      previous = level;
    }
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
   *  The server sends the real numbers when the grip is released. */
  function previewNumbers(list) {
    if (list.dataset.numbering !== "dotted") return;
    const counters = [];
    for (const row of list.querySelectorAll(ROW)) {
      const level = Number(row.style.getPropertyValue("--level") || row.dataset.level);
      counters.length = Math.min(counters.length, level + 1);
      if (counters.length === level + 1) counters[level] += 1;
      else { while (counters.length < level) counters.push(1); counters.push(1); }
      const number = row.querySelector(".sbl-number");
      if (number) number.textContent = counters.join(".");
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

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !document.querySelector("dialog.sbl-dialog[open]")) {
      for (const list of document.querySelectorAll(LIST)) {
        selectionOf(list).clear();
        applySelection(list);
      }
      return;
    }
    const row = rowFor(event);
    if (!row) return;

    if (event.target.matches(".sbl-shove") && event.key.startsWith("Arrow")) {
      setOnly(row, event.shiftKey);   // native range keys shove; Shift = without children
      return;
    }
    if (!event.altKey) return;
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      shoveBy(row, event.key === "ArrowRight" ? 1 : -1, event.shiftKey);
      event.preventDefault();
    } else if (event.key.toLowerCase() === "t" || event.code === "KeyT") {
      row.querySelector(".sbl-type")?.click();
      event.preventDefault();
    } else if (event.key === "Enter") {
      openEditor(row);
      event.preventDefault();
    }
  });

  // Keep focus in the same record (and column) after the list is re-rendered.
  let focusAfterSwap = null;
  const scrollAfterSwap = new Map(); // list id -> scrollTop
  document.addEventListener("htmx:beforeRequest", () => {
    const active = document.activeElement;
    focusAfterSwap = active && active.id && active.closest(LIST) ? active.id : null;
  });
  document.addEventListener("htmx:beforeSwap", (event) => {
    const target = event.detail.target;
    if (target?.matches?.(LIST)) scrollAfterSwap.set(target.id, target.scrollTop);
  });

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
    openDialog(list, `${row.dataset.pk}/edit/`);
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
        toast(t(list, "deleted", { n: list.dataset.deleted }), {
          label: t(list, "undo"), run: () => actions.undo(document.getElementById(id)),
        }, list);
        delete list.dataset.deleted;
      }
      if (list.dataset.message) {
        toast(list.dataset.message, null, list);
        delete list.dataset.message;
      }
      const fresh = list.querySelector("[data-autofocus]");
      if (fresh) {
        fresh.removeAttribute("data-autofocus");
        (fresh.querySelector(".sbl-input") || fresh).focus();
        fresh.scrollIntoView({ block: "nearest" });
        focusAfterSwap = null;
      }
    }
    document.querySelectorAll(LIST).forEach(applySelection);
    for (const [id, top] of scrollAfterSwap) {
      const list = document.getElementById(id);
      if (list) list.scrollTop = top;
    }
    scrollAfterSwap.clear();
    if (focusAfterSwap) {
      const element = document.getElementById(focusAfterSwap);
      if (element && element !== document.activeElement) element.focus();
      focusAfterSwap = null;
    }
  });

  document.addEventListener("htmx:afterRequest", (event) => {
    const element = event.detail.elt;
    if (event.detail.successful && element.matches?.(".sbl-input")) {
      const cell = element.closest(".sbl-cell");
      if (cell?.classList.contains("has-error")) {
        cell.classList.remove("has-error");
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
  const rowsOf = (list) => [...list.querySelectorAll(ROW)];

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
    insert: (list, row) => post(list, "insert/", { target: row?.dataset.pk || "", place: "after" }),
    "insert-before": (list, row) => post(list, "insert/", { target: row?.dataset.pk || "", place: "before" }),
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
    print: (list) => openDialog(list, "print/"),
    "move-up": (list, row) => moveStep(list, row, -1),
    "move-down": (list, row) => moveStep(list, row, +1),
  };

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
      actions[item.dataset.action]?.(list, row);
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
  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented) return;
    const row = rowFor(event);
    const list = row?.closest(LIST) || event.target.closest?.(LIST);
    if (!isEditing(list)) return;
    const inText = event.target.matches?.("input[type=text], input[type=number], textarea, select");
    const ctrl = event.ctrlKey || event.metaKey;
    let action = null;
    if (event.key === "Insert") action = event.shiftKey ? "insert-before" : "insert";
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
    event.preventDefault();
    actions[action](list, row);
  });

  // ---------------------------------------------------------------- vertical drag & drop
  // Grab a record by its number and drop it between two others. The selection
  // (or the record) moves with its branches; the server fits the level.
  let drag = null;

  document.addEventListener("pointerdown", (event) => {
    const handle = event.target.closest(".sbl-num");
    if (!handle || event.button !== 0 || event.ctrlKey || event.metaKey) return;
    const row = handle.closest(ROW);
    const list = row?.closest(LIST);
    if (!row || !isEditing(list)) return;
    drag = { list, row, startY: event.clientY, active: false, target: null, place: null };
  });

  function startDrag() {
    const { list, row } = drag;
    drag.ids = selectionOf(list).has(row.dataset.pk) ? idsFor(list, row) : [row.dataset.pk];
    drag.moving = new Set();
    for (const pk of drag.ids) {
      const r = list.querySelector(`${ROW}[data-pk="${pk}"]`);
      if (r) branchRows(r).forEach((b) => drag.moving.add(b));
    }
    drag.moving.forEach((r) => r.classList.add("is-moving"));
    document.documentElement.classList.add("sbl-dragging");
    drag.active = true;
  }

  function clearDrop() {
    drag?.list.querySelectorAll(".drop-before, .drop-after").forEach((r) => r.classList.remove("drop-before", "drop-after"));
  }

  document.addEventListener("pointermove", (event) => {
    if (!drag) return;
    if (!drag.active) {
      if (Math.abs(event.clientY - drag.startY) < 6) return;
      startDrag();
    }
    event.preventDefault();
    const { list } = drag;
    const box = list.getBoundingClientRect();
    if (event.clientY < box.top + 40) list.scrollTop -= 12;
    else if (event.clientY > box.bottom - 40) list.scrollTop += 12;

    clearDrop();
    drag.target = null;
    const over = document.elementFromPoint(event.clientX, event.clientY)?.closest(ROW);
    if (!over || over.closest(LIST) !== list || drag.moving.has(over)) return;
    const r = over.getBoundingClientRect();
    drag.place = event.clientY < r.top + r.height / 2 ? "before" : "after";
    drag.target = over;
    over.classList.add(drag.place === "before" ? "drop-before" : "drop-after");
  });

  function endDrag(commit) {
    if (!drag) return;
    if (drag.active) {
      clearDrop();
      drag.moving.forEach((r) => r.classList.remove("is-moving"));
      document.documentElement.classList.remove("sbl-dragging");
      if (commit && drag.target) {
        post(drag.list, "move/", { ids: drag.ids.join(","), target: drag.target.dataset.pk, place: drag.place });
      }
    }
    drag = null;
  }
  document.addEventListener("pointerup", () => endDrag(true));
  document.addEventListener("pointercancel", () => endDrag(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && drag?.active) endDrag(false);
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

  document.addEventListener("pointerover", (event) => {
    const element = event.target.closest?.(`${TIPPABLE}, [data-sbl-tip]`);
    if (!element || element === tipFor) return;
    if (element.hasAttribute("title")) {
      element.dataset.sblTip = element.getAttribute("title");
      element.removeAttribute("title");        // no native tooltip on top of ours
    }
    hideTip();
    if (event.pointerType === "touch") return;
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
