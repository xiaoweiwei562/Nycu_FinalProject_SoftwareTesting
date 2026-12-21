"""Second chance for changes on lines that no test executes."""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
import subprocess

from .coverage_mapper import CoverageMap
from .diff_parser import DiffResult


def read_base_file(repo_path: Path, base_ref: str, rel_path: str) -> str | None:
    """Text of ``rel_path`` at ``base_ref``, or None if it did not exist there."""
    proc = subprocess.run(
        ["git", "show", f"{base_ref}:./{rel_path}"],
        cwd=str(repo_path), capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.stdout if proc.returncode == 0 else None


def _function_ranges(source: str) -> list[range]:
    """Line ranges of all functions, decorators included, innermost first."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            found.append(range(start, node.end_lineno + 1))
    return sorted(found, key=len)


def widen_to_functions(
    diff: DiffResult,
    coverage_map: CoverageMap,
    base_source: Callable[[str], str | None],
) -> DiffResult:
    """Use the whole enclosing function when no test executed any changed line.

    Default arguments and decorators run at import time, comments and blank
    lines never run, so line coverage credits no test with a change there. The
    tests that run the function around it are the best remaining candidates.
    The diff is returned unchanged if at least one changed line is covered, or
    if no changed line is inside a function.
    """
    if not diff.changed_code_lines or diff.renamed_code_files:
        return diff
    for files in coverage_map.test_to_lines.values():
        for rel_file, changed in diff.changed_code_lines.items():
            if not changed.isdisjoint(files.get(rel_file, ())):
                return diff

    widened: dict[str, set[int]] = {}
    for rel_file, changed in diff.changed_code_lines.items():
        functions = _function_ranges(base_source(rel_file) or "")
        for line in changed:
            around = next((r for r in functions if line in r), None)
            if around is not None:
                widened.setdefault(rel_file, set()).update(around)
    return replace(diff, changed_code_lines=widened, widened_to_functions=True) if widened else diff
