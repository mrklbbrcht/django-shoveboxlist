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
    numbered: bool = True         # False: no number and not counted (path is then empty)
    hidden_numbers: int = 0       # collapsed and not numbered: numbers its hidden branch takes here
    subtotals: dict[str, Decimal] = field(default_factory=dict)


def build_tree(
    items: Iterable[Any],
    *,
    level_of: Callable[[Any], int],
    collapsed_of: Callable[[Any], bool] = lambda item: False,
    numbering: Callable[[Sequence[int], Any], str] = dotted,
    numbered: Callable[[Any], bool] = lambda item: True,
    sums: dict[str, Callable[[Any], Decimal | None]] | None = None,
    max_level: int | None = None,
) -> tuple[list[Node], dict[str, Decimal]]:
    """Walk the ordered items once and derive everything the widget needs.

    ``sums`` maps a name to a function returning the value a record
    contributes (or ``None``). Each node gets the sum of its branch in
    ``node.subtotals``; the grand totals are returned separately.

    Records for which ``numbered`` is false get no number and are not counted.
    What is under them is numbered one level higher, in the sequence of the
    unnumbered record's own siblings, so numbers stay unique and without gaps.
    """
    items = list(items)
    levels = normalize_levels([level_of(i) for i in items], max_level)
    sums = sums or {}

    nodes: list[Node] = []
    counters: list[int] = []
    unnumbered: list[int] = []    # levels of the unnumbered records this one is under
    depths: list[int] = []        # level in the numbering
    for index, (item, level) in enumerate(zip(items, levels)):
        while unnumbered and unnumbered[-1] >= level:
            unnumbered.pop()
        depth = level - len(unnumbered)
        depths.append(depth)
        if numbered(item):
            del counters[depth + 1:]
            if len(counters) == depth + 1:
                counters[depth] += 1
            else:
                counters.append(1)
            path = tuple(counters)
            node = Node(item=item, index=index, level=level, path=path)
            node.number = numbering(path, item)
        else:
            unnumbered.append(level)
            node = Node(item=item, index=index, level=level, path=(), numbered=False)
        node.collapsed = bool(collapsed_of(item))
        node.subtotals = {name: Decimal(0) for name in sums}
        nodes.append(node)

    # children + collapsed branches
    hide_below: int | None = None
    closed = None                 # the collapsed record that hides the current one
    for i, node in enumerate(nodes):
        node.has_children = i + 1 < len(nodes) and nodes[i + 1].level > node.level
        if hide_below is not None and node.level > hide_below:
            node.hidden = True
            if not closed.numbered and node.numbered and depths[i] == depths[closed.index]:
                closed.hidden_numbers += 1
            continue
        closed = node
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


def branch_indices(levels: Sequence[int], indices: Iterable[int]) -> list[int]:
    """The given records plus everything in their branches, in list order."""
    result: set[int] = set()
    for i in sorted(set(indices)):
        result.add(i)
        j = i + 1
        while j < len(levels) and levels[j] > levels[i]:
            result.add(j)
            j += 1
    return sorted(result)


def fit_block(previous: int | None, following: int | None, block: Sequence[int]) -> list[int]:
    """Re-base a block of levels for the gap between two records.

    The block keeps its own shape and, where it can, its own level. Its first
    record lands between the level of the record after the gap (so that record
    keeps a valid parent) and one deeper than the record before it.
    """
    if not block:
        return []
    upper = previous + 1 if previous is not None else 0
    lower = min(following if following is not None else 0, upper)
    first = max(lower, min(block[0], upper))
    delta = first - block[0]
    return [max(0, level + delta) for level in block]


def _collapsed_before(levels: Sequence[int], rest: Sequence[int], gap: int, collapsed: set[int]) -> int | None:
    """Position in ``rest`` of the outermost collapsed record whose branch the gap is in
    or right behind, else None."""
    found = None
    level = None
    for position in range(gap - 1, -1, -1):
        current = levels[rest[position]]
        if level is None or current < level:     # the record before the gap, or an ancestor of it
            level = current
            if (rest[position] in collapsed and position + 1 < len(rest)
                    and levels[rest[position + 1]] > current):
                found = position
        if level == 0:
            break
    return found


def move_block(
    levels: Sequence[int],
    indices: Iterable[int],
    target: int | None,
    place: str = "after",
    max_level: int | None = None,
    collapsed: Iterable[int] = (),
) -> tuple[list[int], list[int]]:
    """Move records (with their branches) before or after ``target``.

    ``target`` None means: to the end. Returns ``(order, new_levels)`` where
    ``order`` lists the original indices in their new order. Behind a record in
    ``collapsed`` that has a branch, the block lands behind that (hidden) branch and
    not inside it, where it would disappear from the screen.
    """
    moved = branch_indices(levels, indices)
    moved_set = set(moved)
    if target is not None and target in moved_set:
        raise ValueError("cannot move records into their own branch")
    rest = [i for i in range(len(levels)) if i not in moved_set]
    if target is None:
        gap = len(rest)
    else:
        gap = rest.index(target) + (1 if place == "after" else 0)
    previous = levels[rest[gap - 1]] if gap > 0 else None
    closed = _collapsed_before(levels, rest, gap, set(collapsed))
    if closed is not None:
        while gap < len(rest) and levels[rest[gap]] > levels[rest[closed]]:
            gap += 1
        previous = levels[rest[closed]] - 1      # at most the level of the collapsed record
    following = levels[rest[gap]] if gap < len(rest) else None
    block = fit_block(previous, following, [levels[i] for i in moved])
    order = rest[:gap] + moved + rest[gap:]
    new_levels = [levels[i] for i in rest[:gap]] + block + [levels[i] for i in rest[gap:]]
    return order, normalize_levels(new_levels, max_level)


def delete_records(levels: Sequence[int], indices: Iterable[int]) -> tuple[list[int], list[int]]:
    """Delete records but not their branches: what was under a deleted record
    moves up one level. Returns ``(kept_indices, new_levels)``."""
    doomed = set(indices)
    adjusted = list(levels)
    for i in sorted(doomed):
        j = i + 1
        while j < len(levels) and levels[j] > levels[i]:
            adjusted[j] -= 1
            j += 1
    kept = [i for i in range(len(levels)) if i not in doomed]
    return kept, normalize_levels([adjusted[i] for i in kept])


def shove_many(
    levels: Sequence[int],
    indices: Iterable[int],
    delta: int,
    *,
    with_children: bool = True,
    max_level: int | None = None,
) -> list[int]:
    """Shove several records by the same number of levels (``delta``).

    Records are handled from top to bottom. With ``with_children`` (and always when
    moving left) a selected record inside the branch of another selected record
    already moves with it and is not shoved a second time. The level rule holds
    for the result.
    """
    levels = list(levels)
    original = list(levels)
    moving_until = -1          # index up to which rows already moved with a branch
    for index in sorted(set(indices)):
        if index <= moving_until:
            continue
        levels = shove(levels, index, levels[index] + delta,
                       with_children=with_children, max_level=max_level)
        if with_children or delta < 0:
            j = index + 1
            while j < len(original) and original[j] > original[index]:
                j += 1
            moving_until = j - 1
    return levels
