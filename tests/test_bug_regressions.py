"""One test per defect found in the final audit; each of them failed before the fix."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
from unittest.mock import MagicMock, patch

import pytest
import requests

from rtp_tool.cli import _split_pytest_args, main
from rtp_tool.coverage_mapper import build_coverage_map
from rtp_tool.diff_parser import DiffResult, get_git_diff, parse_unified_diff
from rtp_tool.llm_prioritizer import LLMConfig, build_prompt, prioritize_by_llm
from rtp_tool.rule_prioritizer import PrioritizationResult, prioritize_by_rule

DIFF = DiffResult(
    changed_code_lines={"pkg/a.py": {1}},
    diff_category="code_change",
    raw_diff="diff --git a/pkg/a.py b/pkg/a.py\n@@ -1 +1 @@\n-a\n+b\n",
)


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def _init_repo(repo: Path, files: dict[str, str]) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")


def _rule(tests: list[str]) -> PrioritizationResult:
    return PrioritizationResult(
        strategy="rule", ordered_tests=list(tests), candidates=list(tests), scores={t: 1 for t in tests}
    )


# ---- secrets ----

def test_gemini_key_never_reaches_the_url_the_error_text_or_the_log(tmp_path: Path):
    sent = {}

    def fake_post(url, params=None, headers=None, **kwargs):
        sent["url"] = requests.Request("POST", url, params=params).prepare().url
        sent["headers"] = headers or {}
        resp = requests.Response()
        resp.status_code, resp.reason, resp.url = 403, "Forbidden", sent["url"]
        return resp

    cfg = LLMConfig(provider="gemini", api_key="SECRET-KEY-123", audit_dir=tmp_path)
    with patch("rtp_tool.llm_prioritizer.requests.post", side_effect=fake_post):
        res = prioritize_by_llm(DIFF, _rule(["t::a", "t::b"]), ["t::a", "t::b"], config=cfg)
    assert res.fallback_used is True
    assert "SECRET-KEY-123" not in sent["url"]
    assert sent["headers"]["x-goog-api-key"] == "SECRET-KEY-123"
    assert "SECRET-KEY-123" not in res.fallback_reason
    assert "SECRET-KEY-123" not in Path(res.audit_log_path).read_text(encoding="utf-8")


def test_key_in_a_custom_base_url_is_masked_in_the_error_text():
    def fake_post(url, **kwargs):
        raise requests.ConnectionError(f"cannot reach {url}?key=SECRET-KEY-123&x=1")

    cfg = LLMConfig(provider="openai", api_key="SECRET-KEY-123", base_url="https://proxy.example/v1")
    with patch("rtp_tool.llm_prioritizer.requests.post", side_effect=fake_post):
        res = prioritize_by_llm(DIFF, _rule(["t::a"]), ["t::a"], config=cfg)
    assert res.fallback_reason.startswith("http_error")
    assert "SECRET-KEY-123" not in res.fallback_reason
    assert "x=1" in res.fallback_reason


# ---- provider replies that used to crash instead of falling back ----

@pytest.mark.parametrize("message", [{"content": None}, {"content": ""}, {}])
def test_empty_openai_reply_falls_back_to_rule(message):
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"choices": [{"message": message}], "usage": None}
    with patch("rtp_tool.llm_prioritizer.requests.post", return_value=resp):
        res = prioritize_by_llm(DIFF, _rule(["t::a"]), ["t::a"], config=LLMConfig(provider="groq", api_key="k"))
    assert res.fallback_used is True
    assert res.ordered_tests == ["t::a"]


# ---- git diff: file names, sub-folders, staged changes, user configuration ----

def test_dot_folder_keeps_its_leading_dot():
    text = "diff --git a/.ci/check.py b/.ci/check.py\n--- a/.ci/check.py\n+++ b/.ci/check.py\n@@ -3 +3 @@\n-a\n+b\n"
    assert parse_unified_diff(text).changed_code_lines == {".ci/check.py": {3}}


def test_unreadable_header_does_not_credit_the_previous_file():
    text = (
        "diff --git a/pkg/a.py b/pkg/a.py\n@@ -2 +2 @@\n-a\n+b\n"
        'diff --git "a/\\346\\270\\254.py" "b/\\346\\270\\254.py"\n@@ -51 +51 @@\n-c\n+d\n'
    )
    assert parse_unified_diff(text).changed_code_lines == {"pkg/a.py": {2}}


def test_non_ascii_file_name_is_matched_to_the_right_file(tmp_path: Path):
    repo = tmp_path / "repo"
    _init_repo(repo, {"alpha.py": "a = 1\nb = 2\n", "測試.py": "x = 1\ny = 2\nz = 3\n"})
    (repo / "alpha.py").write_text("a = 1\nb = 3\n", encoding="utf-8")
    (repo / "測試.py").write_text("x = 1\ny = 2\nz = 4\n", encoding="utf-8")
    assert parse_unified_diff(get_git_diff(repo)).changed_code_lines == {"alpha.py": {2}, "測試.py": {3}}


def test_paths_are_relative_when_the_target_is_a_sub_folder(tmp_path: Path):
    _init_repo(tmp_path / "mono", {"proj/m.py": "a = 1\n", "other/n.py": "b = 1\n"})
    (tmp_path / "mono" / "proj" / "m.py").write_text("a = 2\n", encoding="utf-8")
    (tmp_path / "mono" / "other" / "n.py").write_text("b = 2\n", encoding="utf-8")
    assert parse_unified_diff(get_git_diff(tmp_path / "mono" / "proj")).changed_code_lines == {"m.py": {1}}


@pytest.mark.parametrize("option", ["diff.mnemonicPrefix", "diff.noprefix"])
def test_user_git_configuration_does_not_change_the_result(tmp_path: Path, option: str):
    repo = tmp_path / "repo"
    _init_repo(repo, {"m.py": "a = 1\n"})
    _git(repo, "config", option, "true")
    (repo / "m.py").write_text("a = 2\n", encoding="utf-8")
    assert parse_unified_diff(get_git_diff(repo)).changed_code_lines == {"m.py": {1}}


def test_cli_sees_changes_that_are_already_staged(tmp_path: Path, capsys):
    repo = tmp_path / "repo"
    _init_repo(repo, {"m.py": "def f():\n    return 1\n", "test_m.py": "from m import f\n\ndef test_f():\n    assert f()\n"})
    cov = tmp_path / "cov.json"
    build_coverage_map(repo, output_path=cov)
    (repo / "m.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    _git(repo, "add", "m.py")
    assert main(["prioritize", "--repo", str(repo), "--coverage-map", str(cov)]) == 0
    assert json.loads(capsys.readouterr().out)["candidates"] == ["test_m.py::test_f"]


# ---- coverage: code that runs in a fixture belongs to the test that needs it ----

def test_code_run_by_a_fixture_is_credited_to_the_test(tmp_path: Path):
    repo = tmp_path / "repo"
    _init_repo(repo, {
        "m.py": "def make():\n    return 1\n",
        "test_m.py": "import pytest\nfrom m import make\n\n@pytest.fixture\ndef made():\n    return make()\n\n"
                     "def test_uses_fixture(made):\n    assert made == 1\n\ndef test_other():\n    assert True\n",
    })
    cov = build_coverage_map(repo)
    diff = DiffResult(changed_code_lines={"m.py": {2}}, diff_category="code_change")
    tests = ["test_m.py::test_uses_fixture", "test_m.py::test_other"]
    assert prioritize_by_rule(diff, cov, tests).candidates == ["test_m.py::test_uses_fixture"]


# ---- prompt: the source of the test is found even when nodeids start with a parent folder ----

def test_test_source_is_attached_when_nodeid_has_a_path_prefix(tmp_path: Path):
    repo = tmp_path / "outer" / "inner"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_a.py").write_text("def test_1():\n    assert 41 + 1 == 42\n", encoding="utf-8")
    nodeid = "outer/inner/tests/test_a.py::test_1"
    prompt, _ = build_prompt(DIFF, [nodeid], {nodeid: 1}, repo_path=repo)
    assert "assert 41 + 1 == 42" in prompt
    names_only, _ = build_prompt(DIFF, [nodeid], {nodeid: 1}, repo_path=repo, config=LLMConfig(include_test_source=False))
    assert "assert 41 + 1 == 42" not in names_only


# ---- CLI ----

def test_missing_coverage_file_is_reported_instead_of_ignored(tmp_path: Path, capsys):
    repo = tmp_path / "repo"
    _init_repo(repo, {"test_m.py": "def test_ok():\n    assert True\n"})
    assert main(["prioritize", "--repo", str(repo), "--coverage-map", str(tmp_path / "typo.json")]) == 1
    assert "typo.json" in capsys.readouterr().err


def test_pytest_args_keep_quoted_values_and_windows_paths():
    assert _split_pytest_args("") is None
    assert _split_pytest_args('-k "a or b" --ignore=tests/x.py') == ["-k", "a or b", "--ignore=tests/x.py"]
    with patch("rtp_tool.cli.os.name", "nt"):
        assert _split_pytest_args(r"--ignore=tests\x.py") == [r"--ignore=tests\x.py"]
