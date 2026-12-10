/* django-shoveboxlist 2 — the thin client layer.
 *
 * Phase 1: selection only (Ctrl/Cmd+click toggles, Escape clears).
 * Selection lives here, as a set of record ids per list, and is re-applied
 * after every htmx swap so that server re-renders never lose it.
 * Later phases add: grip shoving, drag & drop, context menu, keyboard.
 */
(() => {
  "use strict";

  const selections = new Map(); // list id -> Set of record pks

  const selectionOf = (list) => {
    if (!selections.has(list.id)) selections.set(list.id, new Set());
    return selections.get(list.id);
  };

  const apply = (list) => {
    const selected = selectionOf(list);
    for (const row of list.querySelectorAll(".sbl-row")) {
      const on = selected.has(row.dataset.pk);
      row.classList.toggle("is-selected", on);
      row.setAttribute("aria-selected", on ? "true" : "false");
    }
  };

  document.addEventListener("click", (event) => {
    const row = event.target.closest(".sbl-row");
    if (!row || !(event.ctrlKey || event.metaKey)) return;
    const list = row.closest("[data-sbl]");
    const selected = selectionOf(list);
    const pk = row.dataset.pk;
    selected.has(pk) ? selected.delete(pk) : selected.add(pk);
    apply(list);
    event.preventDefault();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    for (const list of document.querySelectorAll("[data-sbl]")) {
      selectionOf(list).clear();
      apply(list);
    }
  });

  document.addEventListener("htmx:afterSettle", (event) => {
    const list = event.target.closest?.("[data-sbl]") || event.target.querySelector?.("[data-sbl]");
    if (list) apply(list);
  });

  // Public hook for later phases (and for your own code).
  window.shoveboxlist = {
    selected: (list) => [...selectionOf(list)],
  };
})();
