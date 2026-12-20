"""EP and BVA tests for rtp_tool.diff_parser."""

from rtp_tool.diff_parser import parse_unified_diff


def test_ep_no_change_empty_string():
    res = parse_unified_diff("")
    assert res.diff_category == "no_change"
    assert res.total_changed_code_lines == 0
    assert res.changed_non_code_files == []


def test_ep_no_change_whitespace_only():
    res = parse_unified_diff("   \n\t\n")
    assert res.diff_category == "no_change"
    assert res.total_changed_code_lines == 0


def test_ep_non_code_only_markdown_and_toml():
    diff = """diff --git a/README.md b/README.md
index 1111111..2222222 100644
--- a/README.md
+++ b/README.md
@@ -1 +1 @@
-old
+new
diff --git a/pyproject.toml b/pyproject.toml
index 3333333..4444444 100644
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -5 +5 @@
-version = "0.1"
+version = "0.2"
"""
    res = parse_unified_diff(diff)
    assert res.diff_category == "non_code_only"
    assert res.changed_code_lines == {}
    assert res.total_changed_code_lines == 0
    assert res.changed_non_code_files == ["README.md", "pyproject.toml"]


def test_bva_single_changed_code_line():
    diff = """diff --git a/pkg/calc.py b/pkg/calc.py
index 1111111..2222222 100644
--- a/pkg/calc.py
+++ b/pkg/calc.py
@@ -10 +10 @@
-    return a + b
+    return a - b
"""
    res = parse_unified_diff(diff)
    assert res.diff_category == "code_change"
    assert res.total_changed_code_lines == 1
    assert res.changed_code_lines == {"pkg/calc.py": {10}}


def test_bva_multiple_lines_and_multiple_files():
    diff = """diff --git a/pkg/a.py b/pkg/a.py
--- a/pkg/a.py
+++ b/pkg/a.py
@@ -3,3 +3,2 @@
-x = 1
-y = 2
-z = 3
+x = 10
+z = 30
diff --git a/pkg/b.py b/pkg/b.py
--- a/pkg/b.py
+++ b/pkg/b.py
@@ -20 +20 @@
-return True
+return False
diff --git a/docs/note.md b/docs/note.md
--- a/docs/note.md
+++ b/docs/note.md
@@ -1 +1 @@
-a
+b
"""
    res = parse_unified_diff(diff)
    assert res.diff_category == "code_change"
    assert res.changed_code_lines == {"pkg/a.py": {3, 4, 5}, "pkg/b.py": {20}}
    assert res.total_changed_code_lines == 4
    assert res.changed_non_code_files == ["docs/note.md"]


def test_bva_pure_addition_maps_to_adjacent_base_line():
    diff = """diff --git a/pkg/a.py b/pkg/a.py
--- a/pkg/a.py
+++ b/pkg/a.py
@@ -0,0 +1,2 @@
+def new_fn():
+    return 1
"""
    res = parse_unified_diff(diff)
    assert res.diff_category == "code_change"
    assert res.changed_code_lines == {"pkg/a.py": {1}}


def test_bva_pure_deletion_tracks_deleted_lines():
    diff = """diff --git a/pkg/a.py b/pkg/a.py
--- a/pkg/a.py
+++ b/pkg/a.py
@@ -7,2 +6,0 @@
-old1()
-old2()
"""
    res = parse_unified_diff(diff)
    assert res.diff_category == "code_change"
    assert res.changed_code_lines == {"pkg/a.py": {7, 8}}


def test_py_chmod_without_hunk_treated_as_no_change():
    diff = """diff --git a/pkg/a.py b/pkg/a.py
old mode 100644
new mode 100755
"""
    res = parse_unified_diff(diff)
    assert res.diff_category == "no_change"
    assert res.total_changed_code_lines == 0
