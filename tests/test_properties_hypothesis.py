"""Property-based tests using Hypothesis for core rtp_tool invariants."""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from rtp_tool.coverage_mapper import CoverageMap
from rtp_tool.diff_parser import parse_unified_diff
from rtp_tool.hybrid_prioritizer import prioritize_by_rrf
from rtp_tool.metrics import compute_apfd
from rtp_tool.rule_prioritizer import PrioritizationResult, prioritize_by_rule


@settings(max_examples=100)
@given(text=st.text(max_size=400))
def test_prop_diff_parser_never_crashes_on_arbitrary_text(text: str):
    res = parse_unified_diff(text)
    assert res.diff_category in ("code_change", "non_code_only", "no_change")
    assert res.total_changed_code_lines >= 0
    for lines in res.changed_code_lines.values():
        assert all(isinstance(ln, int) and ln >= 1 for ln in lines)


_PATHS = st.from_regex(r"\.?[a-z]{1,6}(/[a-z]{1,6}){0,2}", fullmatch=True)
_HUNKS = st.tuples(st.integers(0, 500), st.integers(0, 4), st.integers(0, 4))


@settings(max_examples=200, deadline=None)
@given(
    files=st.dictionaries(
        st.tuples(_PATHS, st.sampled_from([".py", ".md"])), st.lists(_HUNKS, min_size=1, max_size=4), max_size=4
    )
)
def test_prop_well_formed_diff_maps_exactly_to_the_base_lines(files):
    # Arbitrary text (above) almost never contains a diff header, so this one builds real ones.
    text: list[str] = []
    expected: dict[str, set[int]] = {}
    other_files: list[str] = []
    for (stem, suffix), hunks in files.items():
        path = stem + suffix
        text.append(f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}")
        lines: set[int] = set()
        for start, removed, added in hunks:
            start = max(start, 1) if removed else start
            text.append(f"@@ -{start},{removed} +{start},{added} @@")
            text += ["-x"] * removed + ["+y"] * added
            if removed:
                lines |= set(range(start, start + removed))
            elif added:
                lines.add(max(1, start))
        if suffix == ".md":
            other_files.append(path)
        elif lines:
            expected[path] = lines
    res = parse_unified_diff("\n".join(text))
    assert res.changed_code_lines == expected
    assert res.changed_non_code_files == other_files
    assert res.diff_category == ("code_change" if expected else "non_code_only" if other_files else "no_change")


@settings(max_examples=80)
@given(
    n_tests=st.integers(min_value=1, max_value=20),
    changed_lines=st.lists(st.integers(min_value=1, max_value=30), min_size=1, max_size=10, unique=True),
    cov_flags=st.lists(st.integers(min_value=1, max_value=30), max_size=15),
)
def test_prop_rule_prioritizer_returns_exact_permutation(
    n_tests: int,
    changed_lines: list[int],
    cov_flags: list[int],
):
    all_tests = [f"tests/test_gen.py::test_{i}" for i in range(n_tests)]
    cov_map = CoverageMap(
        test_to_lines={
            all_tests[i]: {"pkg/mod.py": sorted({ln for ln in cov_flags if (ln + i) % 3 != 0})}
            for i in range(n_tests)
        }
    )
    diff = parse_unified_diff(
        "diff --git a/pkg/mod.py b/pkg/mod.py\n"
        + "\n".join(f"@@ -{ln} +{ln} @@\n-old\n+new" for ln in changed_lines)
    )
    res = prioritize_by_rule(diff, cov_map, all_tests)
    assert len(res.ordered_tests) == len(all_tests)
    assert set(res.ordered_tests) == set(all_tests)


@settings(max_examples=80)
@given(
    n_tests=st.integers(min_value=2, max_value=20),
    changed_lines=st.lists(st.integers(min_value=1, max_value=25), min_size=1, max_size=8, unique=True),
    per_test_lines=st.lists(
        st.lists(st.integers(min_value=1, max_value=25), max_size=10, unique=True),
        min_size=2,
        max_size=20,
    ),
)
def test_prop_rule_prioritizer_candidates_monotonically_non_increasing(
    n_tests: int,
    changed_lines: list[int],
    per_test_lines: list[list[int]],
):
    count = min(n_tests, len(per_test_lines))
    all_tests = [f"tests/test_m.py::test_{i}" for i in range(count)]
    cov_map = CoverageMap(
        test_to_lines={all_tests[i]: {"pkg/m.py": per_test_lines[i]} for i in range(count)}
    )
    diff = parse_unified_diff(
        "diff --git a/pkg/m.py b/pkg/m.py\n"
        + "\n".join(f"@@ -{ln} +{ln} @@\n-a\n+b" for ln in changed_lines)
    )
    res = prioritize_by_rule(diff, cov_map, all_tests)
    cand_scores = [res.scores[t] for t in res.candidates]
    assert cand_scores == sorted(cand_scores, reverse=True)
    assert all(s > 0 for s in cand_scores)
    # Candidates always occupy the prefix of ordered_tests.
    assert res.ordered_tests[: len(res.candidates)] == res.candidates


@settings(max_examples=100)
@given(data=st.data())
def test_prop_apfd_bounds_and_monotonicity(data):
    n = data.draw(st.integers(min_value=1, max_value=500))
    m = data.draw(st.integers(min_value=1, max_value=min(n, 20)))
    ranks = data.draw(st.lists(st.integers(min_value=1, max_value=n), min_size=m, max_size=m, unique=True))
    apfd = compute_apfd(ranks, n)
    assert apfd is not None
    assert 0.0 <= apfd <= 1.0

    # Moving every failing rank to the earliest possible slots 1..m must give >= APFD.
    best_ranks = list(range(1, m + 1))
    assert compute_apfd(best_ranks, n) >= apfd


@settings(max_examples=80)
@given(
    n_tests=st.integers(min_value=2, max_value=20),
    perm_seed=st.randoms(),
)
def test_prop_rrf_returns_exact_permutation(n_tests: int, perm_seed):
    all_tests = [f"tests/test_r.py::test_{i}" for i in range(n_tests)]
    k_cand = max(1, n_tests // 2)
    cands = list(all_tests[:k_cand])
    rule_order = list(cands)
    perm_seed.shuffle(rule_order)
    llm_order = list(cands)
    perm_seed.shuffle(llm_order)
    rem = list(all_tests[k_cand:])

    rule_res = PrioritizationResult(strategy="rule", ordered_tests=rule_order + rem, candidates=rule_order)
    llm_res = PrioritizationResult(strategy="llm", ordered_tests=llm_order + rem, candidates=rule_order)
    fused = prioritize_by_rrf(rule_res, llm_res, all_tests)
    assert len(fused.ordered_tests) == len(all_tests)
    assert set(fused.ordered_tests) == set(all_tests)
    assert fused.fallback_used is False


@settings(max_examples=60)
@given(
    n_tests=st.integers(min_value=2, max_value=20),
    perm_seed=st.randoms(),
)
def test_prop_rrf_consensus_top1_stays_top1(n_tests: int, perm_seed):
    all_tests = [f"tests/test_c.py::test_{i}" for i in range(n_tests)]
    top = all_tests[0]
    rest = list(all_tests[1:])
    r_rest = list(rest)
    l_rest = list(rest)
    perm_seed.shuffle(r_rest)
    perm_seed.shuffle(l_rest)

    rule_res = PrioritizationResult(strategy="rule", ordered_tests=[top] + r_rest, candidates=[top] + r_rest)
    llm_res = PrioritizationResult(strategy="llm", ordered_tests=[top] + l_rest, candidates=[top] + r_rest)
    fused = prioritize_by_rrf(rule_res, llm_res, all_tests)
    assert fused.ordered_tests[0] == top


def test_rrf_falls_back_when_llm_fell_back():
    all_tests = ["t1", "t2", "t3"]
    rule_res = PrioritizationResult(strategy="rule", ordered_tests=all_tests, candidates=["t1", "t2"])
    llm_res = PrioritizationResult(
        strategy="llm",
        ordered_tests=all_tests,
        candidates=["t1", "t2"],
        fallback_used=True,
        fallback_reason="timeout",
    )
    fused = prioritize_by_rrf(rule_res, llm_res, all_tests)
    assert fused.fallback_used is True
    assert fused.fallback_reason == "timeout"
    assert fused.ordered_tests == all_tests

