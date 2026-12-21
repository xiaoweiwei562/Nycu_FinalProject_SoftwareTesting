"""EP, BVA and property tests for the single-line mutant generator."""

from __future__ import annotations

import ast

from hypothesis import given, settings, strategies as st
import pytest

from rtp_tool.mutation import Mutant, apply_mutant, generate_mutants

SOURCE = (
    "def check(a, b, items):\n"
    "    if a == b and not items:\n"
    "        return True\n"
    "    total = a + 1\n"
    "    return total >= b or a in items\n"
)


def _by_operator(source: str = SOURCE) -> dict[str, list[Mutant]]:
    grouped: dict[str, list[Mutant]] = {}
    for mutant in generate_mutants(source, "pkg/mod.py"):
        grouped.setdefault(mutant.operator, []).append(mutant)
    return grouped


def test_ep_each_operator_class_is_generated():
    grouped = _by_operator()
    assert set(grouped) == {"CMP", "BOOL", "ARITH", "CONST_BOOL", "CONST_INT", "NOT_DROP"}
    assert len(grouped["CMP"]) == 3
    assert len(grouped["BOOL"]) == 2


@pytest.mark.parametrize(
    ("operator", "lineno", "expected_line"),
    [
        ("CMP", 2, "    if a != b and not items:\n"),
        ("BOOL", 2, "    if a == b or not items:\n"),
        ("NOT_DROP", 2, "    if a == b and items:\n"),
        ("CONST_BOOL", 3, "        return False\n"),
        ("ARITH", 4, "    total = a - 1\n"),
        ("CONST_INT", 4, "    total = a + 2\n"),
    ],
)
def test_ep_replacement_text_per_operator(operator: str, lineno: int, expected_line: str):
    mutant = next(m for m in _by_operator()[operator] if m.lineno == lineno)
    mutated = apply_mutant(SOURCE, mutant)
    assert mutated.splitlines(keepends=True)[lineno - 1] == expected_line
    assert mutated.count("\n") == SOURCE.count("\n")


def test_ep_membership_and_identity_swaps():
    grouped = _by_operator("def f(a, b):\n    return a is None, a is not b, a not in b\n")
    replacements = sorted(m.replacement.strip() for m in grouped["CMP"])
    assert replacements == ["in", "is", "is not"]


def test_bva_empty_source_has_no_mutants():
    assert generate_mutants("", "pkg/empty.py") == []


def test_bva_source_without_operators_has_no_mutants():
    assert generate_mutants("x = 'text'\n", "pkg/plain.py") == []


def test_bva_syntax_error_source_returns_empty_list():
    assert generate_mutants("def broken(:\n", "pkg/bad.py") == []


def test_skips_chained_comparison_multiline_and_non_ascii_lines():
    source = (
        "def f(a, b, c):\n"
        "    x = a < b < c\n"
        "    y = (a ==\n"
        "         b)\n"
        "    z = a == b  # caf\u00e9\n"
        "    return x, y, z\n"
    )
    assert generate_mutants(source, "pkg/skip.py") == []


def test_parenthesised_operands_are_not_mutated_by_mistake():
    # The gap between the operands is ") == (" here, so the operator cannot be replaced safely.
    assert "CMP" not in _by_operator("def f(a, b):\n    return (a) == (b)\n")


def test_mutant_id_and_dict_roundtrip():
    mutant = _by_operator()["ARITH"][0]
    assert mutant.mutant_id == "pkg/mod.py:4:13:ARITH"
    data = mutant.to_dict()
    assert data["mutant_id"] == mutant.mutant_id
    assert Mutant(**{k: v for k, v in data.items() if k != "mutant_id"}) == mutant


def test_apply_keeps_crlf_line_endings():
    source = SOURCE.replace("\n", "\r\n")
    mutant = _by_operator(source)["ARITH"][0]
    mutated = apply_mutant(source, mutant)
    assert mutated.count("\r\n") == source.count("\r\n")
    assert "a - 1" in mutated


def test_fault_apply_rejects_stale_or_out_of_range_mutant():
    mutant = _by_operator()["ARITH"][0]
    with pytest.raises(ValueError, match="does not match"):
        apply_mutant(SOURCE.replace("a + 1", "a * 1"), mutant)
    far = Mutant("pkg/mod.py", 99, 0, 1, "CMP", "=", "!")
    with pytest.raises(ValueError, match="out of range"):
        apply_mutant(SOURCE, far)


_NAMES = st.sampled_from(["a", "b", "c"])
_CMP = st.sampled_from(["==", "!=", "<", "<=", ">", ">=", "is", "is not", "in", "not in"])
_JOIN = st.sampled_from(["and", "or"])


@settings(max_examples=100)
@given(
    left=_NAMES,
    op1=_CMP,
    mid=_NAMES,
    join=_JOIN,
    right=_NAMES,
    op2=_CMP,
    number=st.integers(min_value=0, max_value=999),
    negate=st.booleans(),
)
def test_prop_every_mutant_parses_and_changes_exactly_one_line(left, op1, mid, join, right, op2, number, negate):
    prefix = "not " if negate else ""
    source = (
        "def f(a, b, c):\n"
        f"    flag = {prefix}a {op1} {mid} {join} {right} {op2} c\n"
        f"    return flag, {left} + {number}\n"
    )
    mutants = generate_mutants(source, "pkg/gen.py")
    assert mutants, "generated source always contains mutable operators"
    assert len({m.mutant_id for m in mutants}) == len(mutants)
    original_lines = source.splitlines()
    for mutant in mutants:
        mutated = apply_mutant(source, mutant)
        ast.parse(mutated)
        changed = [i for i, (x, y) in enumerate(zip(original_lines, mutated.splitlines())) if x != y]
        assert changed == [mutant.lineno - 1]
        assert len(mutated.splitlines()) == len(original_lines)


def test_form_feed_does_not_shift_line_numbers():
    # ast counts lines by "\n" only; a form feed must not move a mutant onto the wrong line.
    source = "x = 1\x0c\ny = 2 + 3\nz = 4 + 5\n"
    arith = [m for m in generate_mutants(source, "pkg/ff.py") if m.operator == "ARITH"]
    assert [m.lineno for m in arith] == [2, 3]
    assert apply_mutant(source, arith[1]) == "x = 1\x0c\ny = 2 + 3\nz = 4 - 5\n"
