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


def numbers(rows, **kw):
    kw.setdefault("numbered", lambda r: r.kind != "C")
    return [n.number for n in build(rows, **kw)[0]]


def test_unnumbered_records_are_not_counted():
    rows = [R(0, kind="T"), R(1, kind="T"), R(2, kind="C"), R(2), R(2)]
    assert numbers(rows) == ["1", "1.1", "", "1.1.1", "1.1.2"]
    assert numbers(rows, numbered=lambda r: True) == ["1", "1.1", "1.1.1", "1.1.2", "1.1.3"]


def test_records_under_an_unnumbered_record_count_with_its_siblings():
    assert numbers([R(0, kind="T"), R(1), R(1, kind="C"), R(2), R(1)]) == ["1", "1.1", "", "1.2", "1.3"]
    # a branch under a comment, and a comment under a comment
    rows = [R(0), R(0, kind="C"), R(1), R(2), R(1, kind="C"), R(2), R(3), R(0)]
    assert numbers(rows) == ["1", "", "2", "2.1", "", "3", "3.1", "4"]


def test_list_starting_with_an_unnumbered_record():
    assert numbers([R(0, kind="C"), R(0), R(1)]) == ["", "1", "1.1"]
    assert numbers([R(0, kind="C"), R(1), R(2), R(0)]) == ["", "1", "1.1", "2"]


def test_numbering_function_is_not_called_for_unnumbered_records():
    seen = []
    numbers([R(0), R(0, kind="C")], numbering=lambda path, item: seen.append(item.kind) or "x")
    assert seen == ["N"]


def test_unnumbered_records_keep_level_and_subtotals():
    nodes, totals = build([R(0, kind="C"), R(1, Decimal("5"))], numbered=lambda r: r.kind != "C")
    assert [n.level for n in nodes] == [0, 1]
    assert nodes[0].subtotals["amount"] == 5 and totals["amount"] == 5


def test_collapsed_unnumbered_record_knows_the_numbers_it_hides():
    rows = [R(0, kind="C", collapsed=True), R(1), R(2), R(1, kind="C"), R(2), R(0)]
    nodes, _ = build(rows, numbered=lambda r: r.kind != "C")
    assert [n.number for n in nodes] == ["", "1", "1.1", "", "2", "3"]
    assert nodes[0].hidden_numbers == 2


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


from tree import branch_indices, fit_block, move_block  # noqa: E402

#            0  1  2  3  4  5  6
SECTIONS = [0, 1, 2, 2, 0, 1, 1]   # 1 / 1.1 / 1.1.1 / 1.1.2 / 2 / 2.1 / 2.2


def test_branch_indices():
    assert branch_indices(SECTIONS, [1]) == [1, 2, 3]
    assert branch_indices(SECTIONS, [3, 0]) == [0, 1, 2, 3]
    assert branch_indices(SECTIONS, [6]) == [6]


def test_fit_block_keeps_level_when_valid():
    assert fit_block(2, 0, [0, 1]) == [0, 1]      # a title between sections stays a title
    assert fit_block(2, 0, [2]) == [2]            # an item there joins the section above
    assert fit_block(0, 1, [2, 3]) == [1, 2]      # right under a title: becomes its first child
    assert fit_block(None, 0, [3]) == [0]         # at the very top
    assert fit_block(1, None, [0]) == [0]         # at the end


def test_move_section_after_other_section():
    # move "1.1" (with its children) after "2.2"
    order, levels = move_block(SECTIONS, [1], 6, "after")
    assert order == [0, 4, 5, 6, 1, 2, 3]
    assert levels == [0, 0, 1, 1, 1, 2, 2]


def test_move_before_title():
    # move "2.2" before "2": it may stay at level 1 (joins section 1)
    order, levels = move_block(SECTIONS, [6], 4, "before")
    assert order == [0, 1, 2, 3, 6, 4, 5]
    assert levels == [0, 1, 2, 2, 1, 0, 1]


def test_move_to_end_and_into_own_branch():
    order, levels = move_block(SECTIONS, [0], None)
    assert order == [4, 5, 6, 0, 1, 2, 3]
    assert levels == [0, 1, 1, 0, 1, 2, 2]
    import pytest
    with pytest.raises(ValueError):
        move_block(SECTIONS, [1], 2, "after")


def test_move_behind_a_collapsed_record_stays_visible():
    #         0  1  2  3  4; record 0 is collapsed and hides 1 and 2
    levels = [0, 1, 1, 0, 1]
    # behind the hidden branch, at the level of the collapsed record: not inside it
    assert move_block(levels, [4], 3, "before", collapsed=[0]) == ([0, 1, 2, 4, 3], [0, 1, 1, 0, 0])
    assert move_block(levels, [4], 0, "after", collapsed=[0]) == ([0, 1, 2, 4, 3], [0, 1, 1, 0, 0])
    # a collapsed record without a branch hides nothing
    assert move_block([0, 0, 1], [2], 0, "after", collapsed=[0]) == ([0, 2, 1], [0, 1, 0])
    # behind another record nothing changes
    assert move_block(levels, [1], None, collapsed=[0])[1] == [0, 1, 0, 1, 1]


from tree import delete_records  # noqa: E402


def test_delete_moves_children_up():
    # delete "1": 1.1 and its children move up; section 2 is untouched
    assert delete_records(SECTIONS, [0]) == ([1, 2, 3, 4, 5, 6], [0, 1, 1, 0, 1, 1])
    # delete a title and its sub-title: grandchildren move up two levels
    assert delete_records(SECTIONS, [0, 1]) == ([2, 3, 4, 5, 6], [0, 0, 0, 1, 1])
    assert delete_records([0, 1], [1]) == ([0], [0])


from tree import shove_many  # noqa: E402


def test_shove_many_moves_every_selected_record():
    #         0  1  2  3  4  5
    levels = [0, 1, 1, 1, 0, 1]
    # 1.2 and 1.3 one level right: both become children of 1.1
    assert shove_many(levels, [2, 3], 1) == [0, 1, 2, 2, 0, 1]


def test_shove_many_does_not_move_a_selected_child_twice():
    levels = [0, 0, 1, 1, 0]
    # the title (1) and its child (2) both selected, to the right: the child moves once
    assert shove_many(levels, [1, 2], 1) == [0, 1, 2, 2, 0]
    # to the left as well
    assert shove_many([0, 1, 2, 2, 1], [1, 2], -1) == [0, 0, 1, 1, 1]


def test_shove_many_only_the_records_and_level_rule():
    # without children: the selected records move, the others stay where the rule allows
    assert shove_many([0, 1, 1, 2, 1], [2, 4], 1, with_children=False) == [0, 1, 2, 2, 2]
    # the first record never leaves level 0
    assert shove_many([0, 0, 0], [0, 1, 2], 1) == [0, 1, 1]
