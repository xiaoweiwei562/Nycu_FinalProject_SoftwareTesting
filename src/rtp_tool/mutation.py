"""Single-line source mutants used to seed regressions that only old tests can catch."""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass

_COMPARE_SWAP = {
    ast.Eq: ("==", "!="),
    ast.NotEq: ("!=", "=="),
    ast.Lt: ("<", ">="),
    ast.GtE: (">=", "<"),
    ast.Gt: (">", "<="),
    ast.LtE: ("<=", ">"),
    ast.Is: ("is", "is not"),
    ast.IsNot: ("is not", "is"),
    ast.In: ("in", "not in"),
    ast.NotIn: ("not in", "in"),
}
_BOOL_SWAP = {ast.And: ("and", "or"), ast.Or: ("or", "and")}
_ARITH_SWAP = {ast.Add: ("+", "-"), ast.Sub: ("-", "+")}


@dataclass(frozen=True)
class Mutant:
    """One text replacement on a single source line."""

    rel_file: str
    lineno: int
    col: int
    end_col: int
    operator: str
    original: str
    replacement: str

    @property
    def mutant_id(self) -> str:
        return f"{self.rel_file}:{self.lineno}:{self.col}:{self.operator}"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["mutant_id"] = self.mutant_id
        return data


def _between(lines: list[str], left: ast.AST, right: ast.AST) -> tuple[int, int, int, str] | None:
    """Return (lineno, col, end_col, text) of the gap between two nodes on one ASCII line."""
    l_line = getattr(left, "end_lineno", None)
    r_line = getattr(right, "lineno", None)
    if l_line is None or r_line is None or l_line != r_line:
        return None
    line = lines[l_line - 1]
    if not line.isascii():
        return None
    col, end_col = left.end_col_offset, right.col_offset
    if col is None or end_col is None or end_col <= col:
        return None
    return l_line, col, end_col, line[col:end_col]


def generate_mutants(source: str, rel_file: str) -> list[Mutant]:
    """List every supported single-line mutant of ``source`` in source order.

    Operators: comparison swap (CMP), and/or swap (BOOL), +/- swap (ARITH),
    True/False flip (CONST_BOOL), integer + 1 (CONST_INT) and ``not`` removal
    (NOT_DROP). Mutants whose result no longer parses are dropped.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    # ast counts lines by "\n" only; str.splitlines() would also break on form feeds and shift line numbers.
    lines = source.split("\n")
    found: list[Mutant] = []

    def add(lineno: int, col: int, end_col: int, operator: str, original: str, replacement: str) -> None:
        found.append(Mutant(rel_file, lineno, col, end_col, operator, original, replacement))

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            pair = _COMPARE_SWAP.get(type(node.ops[0]))
            gap = _between(lines, node.left, node.comparators[0])
            if pair and gap and " ".join(gap[3].split()) == pair[0]:
                add(gap[0], gap[1], gap[2], "CMP", gap[3], f" {pair[1]} ")
        elif isinstance(node, ast.BoolOp) and len(node.values) == 2:
            pair = _BOOL_SWAP.get(type(node.op))
            gap = _between(lines, node.values[0], node.values[1])
            if pair and gap and gap[3].strip() == pair[0]:
                add(gap[0], gap[1], gap[2], "BOOL", gap[3], f" {pair[1]} ")
        elif isinstance(node, ast.BinOp):
            pair = _ARITH_SWAP.get(type(node.op))
            gap = _between(lines, node.left, node.right)
            if pair and gap and gap[3].strip() == pair[0]:
                add(gap[0], gap[1], gap[2], "ARITH", gap[3], f" {pair[1]} ")
        elif isinstance(node, ast.Constant) and node.lineno == node.end_lineno:
            line = lines[node.lineno - 1]
            if not line.isascii():
                continue
            text = line[node.col_offset : node.end_col_offset]
            if isinstance(node.value, bool):
                if text == str(node.value):
                    add(node.lineno, node.col_offset, node.end_col_offset, "CONST_BOOL", text, str(not node.value))
            elif isinstance(node.value, int) and text == str(node.value):
                add(node.lineno, node.col_offset, node.end_col_offset, "CONST_INT", text, str(node.value + 1))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) and node.lineno == node.end_lineno:
            line = lines[node.lineno - 1]
            if not line.isascii():
                continue
            text = line[node.col_offset : node.end_col_offset]
            operand = line[node.operand.col_offset : node.operand.end_col_offset]
            if text.startswith("not ") and operand:
                add(node.lineno, node.col_offset, node.end_col_offset, "NOT_DROP", text, operand)

    valid: list[Mutant] = []
    for mutant in sorted(set(found), key=lambda m: (m.lineno, m.col, m.operator)):
        try:
            ast.parse(apply_mutant(source, mutant))
        except SyntaxError:
            continue
        valid.append(mutant)
    return valid


def apply_mutant(source: str, mutant: Mutant) -> str:
    """Return ``source`` with ``mutant`` applied; raise ValueError if it does not fit."""
    lines = source.split("\n")
    if mutant.lineno < 1 or mutant.lineno > len(lines):
        raise ValueError(f"line {mutant.lineno} out of range for {mutant.rel_file}")
    line = lines[mutant.lineno - 1]
    if line[mutant.col : mutant.end_col] != mutant.original:
        raise ValueError(f"source does not match mutant {mutant.mutant_id}")
    lines[mutant.lineno - 1] = line[: mutant.col] + mutant.replacement + line[mutant.end_col :]
    return "\n".join(lines)
