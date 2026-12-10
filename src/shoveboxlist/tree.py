"""Pure-Python core of the shoveboxlist: no Django imports.

A shoveboxlist is a flat, ordered list in which every record has a level
(0..n). The hierarchy follows from order + level alone:

* the parent of a record is the nearest preceding record with a lower level;
* a branch is a record plus all following records with a higher level;
* a record may be at most one level deeper than its predecessor.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable, Iterable, Sequence


def dotted(path: Sequence[int], item: Any = None) -> str:
    """Default numbering: 1, 1.1, 1.1.2, ..."""
    return ".".join(str(n) for n in path)


def normalize_levels(levels: Sequence[int], max_level: int | None = None) -> list[int]:
    """Clamp levels so that the list is a valid tree.

    The first record is at level 0, every next one at most one level deeper
    than its predecessor, and never deeper than ``max_level``.
    """
    result: list[int] = []
    previous = -1
    for level in levels:
        level = max(0, min(int(level), previous + 1))
        if max_level is not None:
            level = min(level, max_level)
        result.append(level)
        previous = level
    return result


@dataclass
class Node:
    item: Any
    index: int
    level: int
    path: tuple[int, ...]
    number: str = ""
    has_children: bool = False
    collapsed: bool = False
    hidden: bool = False          # inside a collapsed branch
    subtotals: dict[str, Decimal] = field(default_factory=dict)


def build_tree(
    items: Iterable[Any],
    *,
    level_of: Callable[[Any], int],
    collapsed_of: Callable[[Any], bool] = lambda item: False,
    numbering: Callable[[Sequence[int], Any], str] = dotted,
    sums: dict[str, Callable[[Any], Decimal | None]] | None = None,
    max_level: int | None = None,
) -> tuple[list[Node], dict[str, Decimal]]:
    """Walk the ordered items once and derive everything the widget needs.

    ``sums`` maps a name to a function returning the value a record
    contributes (or ``None``). Each node gets the sum of its branch in
    ``node.subtotals``; the grand totals are returned separately.
    """
    items = list(items)
    levels = normalize_levels([level_of(i) for i in items], max_level)
    sums = sums or {}

    nodes: list[Node] = []
    counters: list[int] = []
    for index, (item, level) in enumerate(zip(items, levels)):
        del counters[level + 1:]
        if len(counters) == level + 1:
            counters[level] += 1
        else:
            counters.append(1)
        path = tuple(counters)
        node = Node(item=item, index=index, level=level, path=path)
        node.number = numbering(path, item)
        node.collapsed = bool(collapsed_of(item))
        node.subtotals = {name: Decimal(0) for name in sums}
        nodes.append(node)

    # children + collapsed branches
    hide_below: int | None = None
    for i, node in enumerate(nodes):
        node.has_children = i + 1 < len(nodes) and nodes[i + 1].level > node.level
        if hide_below is not None and node.level > hide_below:
            node.hidden = True
            continue
        hide_below = node.level if (node.collapsed and node.has_children) else None

    # subtotals: every value is added to the record itself and all its ancestors
    totals = {name: Decimal(0) for name in sums}
    stack: list[Node] = []
    for node in nodes:
        while stack and stack[-1].level >= node.level:
            stack.pop()
        stack.append(node)
        for name, func in sums.items():
            value = func(node.item)
            if value is None:
                continue
            value = Decimal(value)
            totals[name] += value
            for ancestor in stack:
                ancestor.subtotals[name] += value

    return nodes, totals


def shove(
    levels: Sequence[int],
    index: int,
    new_level: int,
    *,
    with_children: bool = True,
    max_level: int | None = None,
) -> list[int]:
    """Return the levels after shoving record ``index`` to ``new_level``.

    With ``with_children`` the whole branch moves along (the record plus the
    following records that are deeper than it was). Without it, only a move to
    the right leaves the children behind; moving left always takes them along,
    because they cannot stay deeper than one level below it. The result always obeys
    the level rule: the record lands at most one level deeper than the record
    above it; children that would break the rule are pulled back.
    """
    levels = list(levels)
    old = levels[index]
    previous = levels[index - 1] if index > 0 else -1
    new = max(0, min(int(new_level), previous + 1))
    if max_level is not None:
        new = min(new, max_level)
    delta = new - old
    if with_children or delta < 0:
        j = index + 1
        while j < len(levels) and levels[j] > old:
            levels[j] += delta
            j += 1
    levels[index] = new
    return normalize_levels(levels, max_level)
