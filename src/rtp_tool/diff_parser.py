"""Git diff parser for regression test prioritization."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import subprocess
from typing import Literal

DiffCategory = Literal["code_change", "non_code_only", "no_change"]

_DIFF_HEADER_RE = re.compile(r"^diff --git a/(.+?) b/(.+?)$")
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_CODE_EXTENSIONS = {".py"}


@dataclass
class DiffResult:
    """Structured representation of a unified git diff."""

    changed_code_lines: dict[str, set[int]] = field(default_factory=dict)
    # Renamed without an edit: no line is marked, so every test that runs the old file is affected.
    renamed_code_files: set[str] = field(default_factory=set)
    changed_non_code_files: list[str] = field(default_factory=list)
    diff_category: DiffCategory = "no_change"
    raw_diff: str = ""
    # Set by function_fallback: the lines above are whole functions, not only the edited lines.
    widened_to_functions: bool = False

    @property
    def total_changed_code_lines(self) -> int:
        return sum(len(lines) for lines in self.changed_code_lines.values())

    @property
    def changed_code_files(self) -> list[str]:
        return sorted(self.changed_code_lines.keys() | self.renamed_code_files)


def _normalize_path(path: str) -> str:
    return path.replace("\\", "/").removeprefix("./")


def _is_code_file(path: str) -> bool:
    return Path(path).suffix.lower() in _CODE_EXTENSIONS


def parse_unified_diff(diff_text: str) -> DiffResult:
    """Parse ``git diff -U0`` output into code lines and non-code files.

    Line numbers are recorded relative to the **base** (``a/``) version so they
    align directly with coverage maps collected before the change. For pure
    insertions (``old_count == 0``), the adjacent base line ``max(1, old_start)``
    is recorded so tests covering the insertion site remain candidates.
    """
    if not diff_text or not diff_text.strip():
        return DiffResult(diff_category="no_change", raw_diff=diff_text or "")

    changed_code_lines: dict[str, set[int]] = {}
    renamed: set[str] = set()
    non_code_files: list[str] = []
    seen_non_code: set[str] = set()
    current_file: str | None = None
    current_is_code = False

    for line in diff_text.splitlines():
        header_match = _DIFF_HEADER_RE.match(line)
        if header_match:
            old_path = _normalize_path(header_match.group(1))
            new_path = _normalize_path(header_match.group(2))
            chosen = old_path if old_path != "/dev/null" else new_path
            current_file = chosen
            current_is_code = _is_code_file(chosen)
            if not current_is_code and chosen not in seen_non_code:
                seen_non_code.add(chosen)
                non_code_files.append(chosen)
            continue
        if line.startswith("diff --git "):
            # A header we cannot read: forget the previous file instead of crediting it with these hunks.
            current_file = None
            continue

        if current_file is None or not current_is_code:
            continue
        if line.startswith("rename from "):
            renamed.add(current_file)
            continue

        hunk_match = _HUNK_RE.match(line)
        if hunk_match:
            old_start = int(hunk_match.group(1))
            old_count = int(hunk_match.group(2)) if hunk_match.group(2) is not None else 1
            new_count = int(hunk_match.group(4)) if hunk_match.group(4) is not None else 1

            lines_set = changed_code_lines.setdefault(current_file, set())
            if old_count == 0:
                if new_count > 0:
                    # Pure addition: map to adjacent base line.
                    lines_set.add(max(1, old_start))
            else:
                for lineno in range(old_start, old_start + old_count):
                    lines_set.add(lineno)

    # Remove empty entries if a .py file header appeared with no hunks (e.g. chmod).
    changed_code_lines = {k: v for k, v in changed_code_lines.items() if v}
    renamed -= changed_code_lines.keys()

    if changed_code_lines or renamed:
        category: DiffCategory = "code_change"
    elif non_code_files:
        category = "non_code_only"
    else:
        category = "no_change"

    return DiffResult(
        changed_code_lines=changed_code_lines,
        renamed_code_files=renamed,
        changed_non_code_files=non_code_files,
        diff_category=category,
        raw_diff=diff_text,
    )


def get_git_diff(
    repo_path: Path,
    base_ref: str | None = None,
    target_ref: str | None = None,
    pathspecs: list[str] | None = None,
) -> str:
    """Run ``git diff -U0`` in ``repo_path`` and return the unified diff text.

    Paths are relative to ``repo_path`` (which may be a sub-folder of the git
    repo), file names are not escaped, and the output format does not depend on
    the user's own git configuration.
    """
    cmd = [
        "git", "-c", "core.quotepath=off", "diff", "-U0", "--inter-hunk-context=0", "--no-color",
        "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", "--relative",
    ]
    if base_ref and target_ref:
        cmd.extend([base_ref, target_ref])
    elif base_ref:
        cmd.append(base_ref)
    if pathspecs:
        cmd.append("--")
        cmd.extend(pathspecs)

    proc = subprocess.run(
        cmd,
        cwd=str(repo_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return proc.stdout
