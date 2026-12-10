/* django-shoveboxlist 2 — the thin client layer.
 *
 * Only what has to react without a round trip lives here:
 *   - shoving: live feedback while the grip (an <input type=range>) moves,
 *     Alt+←/→ from anywhere in a record, Shift = without children;
 *   - selection: Ctrl/Cmd+click, Escape clears; re-applied after every swap;
 *   - the popup editor (<dialog>), opened by double-click or Alt+Enter;
 *   - Alt+T: next record type;
 *   - error handling: 422 (validation) is swapped, 409 (conflict) reloads the list.
 * Everything else is plain htmx attributes rendered by the server.
 */
(() => {
  "use strict";

  const LIST = "[data-sbl]";
  const ROW = ".sbl-row";
  const selections = new Map(); // list id -> Set of record pks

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

  function previewShove(range) {
    const row = range.closest(ROW);
    const list = row.closest(LIST);
    const max = Number(list.dataset.maxLevel);
    const only = document.getElementById(`${row.id}-only`)?.value === "1";
    const original = levelOf(row);

    // Level rule: at most one deeper than the record above.
    let previous = row.previousElementSibling;
    while (previous && !previous.matches(ROW)) previous = previous.previousElementSibling;
    const ceiling = previous ? Number(previous.style.getPropertyValue("--level") || levelOf(previous)) + 1 : 0;
    const level = Math.max(0, Math.min(Number(range.value), ceiling, max));
    if (Number(range.value) !== level) range.value = level;
    row.style.setProperty("--level", level);

    // The branch follows (always when moving left, see tree.shove).
    const delta = level - original;
    const moveChildren = !only || delta < 0;
    for (const next of rowsAfter(row)) {
      if (levelOf(next) <= original) break;
      const shifted = moveChildren ? levelOf(next) + delta : levelOf(next);
      const shown = Math.max(0, Math.min(shifted, max));
      next.style.setProperty("--level", shown);
      const grip = next.querySelector(".sbl-shove");
      if (grip) grip.value = shown;   // keep each grip on its record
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

  function openEditor(row) {
    const list = row.closest(LIST);
    if (!list.classList.contains("is-editing") || !window.htmx) return;
    const dialog = dialogFor(list);
    const body = dialog.querySelector(".sbl-dialog-body");
    htmx.ajax("GET", `${list.dataset.url}${row.dataset.pk}/edit/`, { target: body, swap: "innerHTML" })
      .then(() => {
        dialog.showModal();
        body.querySelector("input:not([type=hidden]), select, textarea")?.focus();
      });
  }

  document.addEventListener("dblclick", (event) => {
    const row = event.target.closest(ROW);
    if (!row || event.target.closest(".sbl-shove, .sbl-type")) return;
    window.getSelection?.()?.removeAllRanges();
    openEditor(row);
  });

  document.addEventListener("sbl:closeDialog", () => {
    document.querySelectorAll("dialog.sbl-dialog[open]").forEach((d) => d.close());
  });

  // ---------------------------------------------------------------- after swaps
  document.addEventListener("htmx:afterSettle", () => {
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

  function toast(message) {
    const note = document.createElement("div");
    note.className = "sbl-toast";
    note.setAttribute("role", "status");
    note.textContent = message;
    document.body.append(note);
    setTimeout(() => note.remove(), 5000);
  }

  document.addEventListener("htmx:responseError", (event) => {
    const xhr = event.detail.xhr;
    const list = listOf(event.detail.elt);
    if (!list) return;
    if (xhr.status === 409) {
      document.querySelectorAll("dialog.sbl-dialog[open]").forEach((d) => d.close());
      toast(xhr.responseText || "Changed by someone else. Reloaded.");
      reload(list);
    } else {
      toast(`Could not save (${xhr.status}).`);
      reload(list);
    }
  });

  document.addEventListener("htmx:sendError", (event) => {
    if (listOf(event.detail.elt)) toast("No connection: the change was not saved.");
  });

  // Public hook for later phases (and for your own code).
  window.shoveboxlist = {
    selected: (list) => [...selectionOf(list)],
    reload,
    openEditor,
  };
})();
