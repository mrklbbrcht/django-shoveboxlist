"""Tests for the Django-free core. Run with: pytest tests/test_tree.py"""

import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "shoveboxlist"))

from tree import build_tree, dotted, normalize_levels  # noqa: E402


class R:
    def __init__(self, level, amount=None, collapsed=False, kind="N"):
        self.level, self.amount, self.collapsed, self.kind = level, amount, collapsed, kind


def build(rows, **kw):
    return build_tree(
        rows,
        level_of=lambda r: r.level,
        collapsed_of=lambda r: r.collapsed,
        sums={"amount": lambda r: r.amount},
        **kw,
    )


def test_dotted_numbering():
    rows = [R(0), R(1), R(2), R(2), R(1), R(0), R(1)]
    nodes, _ = build(rows)
    assert [n.number for n in nodes] == ["1", "1.1", "1.1.1", "1.1.2", "1.2", "2", "2.1"]


def test_levels_are_clamped_to_plus_one():
    assert normalize_levels([1, 3, 3, 0, 5]) == [0, 1, 2, 0, 1]
    assert normalize_levels([0, 1, 2, 3], max_level=2) == [0, 1, 2, 2]


def test_custom_numbering():
    letters = lambda path, item: ".".join(
        str(n) if depth % 2 == 0 else "abcdefghijklmnopqrstuvwxyz"[n - 1]
        for depth, n in enumerate(path)
    )
    nodes, _ = build([R(0), R(1), R(1), R(2)], numbering=letters)
    assert [n.number for n in nodes] == ["1", "1.a", "1.b", "1.b.1"]


def test_has_children_and_collapse():
    rows = [R(0), R(1, collapsed=True), R(2), R(3), R(1), R(0)]
    nodes, _ = build(rows)
    assert [n.has_children for n in nodes] == [True, True, True, False, False, False]
    assert [n.hidden for n in nodes] == [False, False, True, True, False, False]


def test_collapse_without_children_hides_nothing():
    nodes, _ = build([R(0, collapsed=True), R(0)])
    assert not any(n.hidden for n in nodes)


def test_subtotals_and_totals():
    rows = [
        R(0),                     # 1        -> 35
        R(1),                     # 1.1      -> 30
        R(2, Decimal("10")),      # 1.1.1
        R(2, Decimal("20")),      # 1.1.2
        R(1, Decimal("5")),       # 1.2
        R(0),                     # 2        -> 0
    ]
    nodes, totals = build(rows)
    assert [n.subtotals["amount"] for n in nodes] == [35, 30, 10, 20, 5, 0]
    assert totals == {"amount": Decimal("35")}


def test_empty_list():
    assert build([]) == ([], {"amount": Decimal(0)})


def test_dotted_ignores_item():
    assert dotted((3, 1, 4), object()) == "3.1.4"


from tree import shove  # noqa: E402


def test_shove_moves_whole_branch():
    #        0  1  2  2  1  0
    levels = [0, 1, 2, 2, 1, 0]
    assert shove(levels, 1, 2) == [0, 1, 2, 2, 1, 0]          # can't go deeper than prev + 1
    assert shove(levels, 4, 2) == [0, 1, 2, 2, 2, 0]
    assert shove(levels, 1, 0) == [0, 0, 1, 1, 1, 0]          # branch comes along


def test_shove_only_the_record():
    # to the right: the children stay where they are
    assert shove([0, 1, 1, 2, 2], 2, 2, with_children=False) == [0, 1, 2, 2, 2]
    assert shove([0, 1, 1, 2, 2], 2, 2) == [0, 1, 2, 3, 3]
    # to the left: the children have to come along
    assert shove([0, 1, 2, 2, 1], 1, 0, with_children=False) == [0, 0, 1, 1, 1]


def test_shove_first_record_stays_at_zero():
    assert shove([0, 1], 0, 3) == [0, 1]


def test_shove_respects_max_level():
    assert shove([0, 1, 2, 3], 3, 3, max_level=2) == [0, 1, 2, 2]
    assert shove([0, 1, 1, 2], 2, 2, max_level=2) == [0, 1, 2, 2]
