"""LLM-assisted regression test prioritizer with strict validation and audit logging."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from typing import Callable

import requests

from .diff_parser import DiffResult
from .rule_prioritizer import PrioritizationResult


_DEFAULT_MODELS = {
    "gemini": "gemini-2.5-flash",
    "deepseek": "deepseek-chat",
    "groq": "openai/gpt-oss-120b",
    "openai": "gpt-4o-mini",
    "claude_cli": "claude-sonnet-5-5",
    "mock": "mock-model",
}

_KEY_VARIABLES = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "DEEPSEEK_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY")
_CLAUDE_CLI_SYSTEM_PROMPT = "You are a JSON API. Reply with one JSON object and nothing else."

# Approximate per-1M token pricing (USD) used for budget tracking.
_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.0-flash": (0.10, 0.40),
    "deepseek-chat": (0.27, 1.10),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "openai/gpt-oss-20b": (0.05, 0.20),
    "gpt-4o-mini": (0.15, 0.60),
    "mock-model": (0.0, 0.0),
}

_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)
_IDENT_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{2,}")
_URL_KEY_RE = re.compile(r"([?&](?:key|api_key|token)=)[^&\s]+", re.IGNORECASE)
_STOP_WORDS = {
    "def", "return", "self", "none", "true", "false", "class", "import", "from",
    "for", "while", "with", "not", "and", "else", "elif", "try", "except", "raise",
    "test", "tests", "tomlkit", "assert", "pytest", "param", "benchmarks", "repos",
    "the", "and", "that", "this", "when", "into", "after", "before", "diff", "git",
}


def _shorten_nodeid_for_display(nodeid: str, max_len: int = 85) -> str:
    """Shorten verbose/multi-line parametrized pytest nodeids for compact LLM prompts."""
    cleaned = nodeid.replace("\\", "/")
    marker = "/tests/"
    if marker in cleaned:
        cleaned = "tests/" + cleaned.split(marker, 1)[1]
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3] + "..."
    return cleaned


def _extract_diff_keywords(diff_text: str) -> set[str]:
    """Extract lowercase identifier tokens from git diff lines (never failure info)."""
    keywords: set[str] = set()
    for line in diff_text.splitlines():
        if line.startswith(("+++", "---", "@@", "index ", "diff --git")):
            if line.startswith("diff --git"):
                for tok in _IDENT_RE.findall(line):
                    for part in tok.lower().split("_"):
                        if len(part) >= 3 and part not in _STOP_WORDS:
                            keywords.add(part)
            continue
        if line.startswith(("+", "-")):
            for tok in _IDENT_RE.findall(line[1:]):
                tl = tok.lower()
                if tl not in _STOP_WORDS:
                    keywords.add(tl)
                for part in tl.split("_"):
                    if len(part) >= 3 and part not in _STOP_WORDS:
                        keywords.add(part)
    return keywords


def select_prompt_candidates(
    diff: DiffResult,
    candidates: list[str],
    max_count: int = 120,
) -> list[str]:
    """Select up to ``max_count`` candidates combining top rule order and static lexical overlap.

    Keeps the top half by coverage overlap (rule order), and fills the remaining
    half with candidates whose nodeid tokens best match identifiers in ``git diff``.
    No execution or failure information is ever used.
    """
    if len(candidates) <= max_count:
        return list(candidates)

    head_size = max_count // 2
    head = list(candidates[:head_size])
    tail = list(candidates[head_size:])
    keywords = _extract_diff_keywords(diff.raw_diff)

    def _lex_score(idx_nodeid: tuple[int, str]) -> tuple[int, int]:
        orig_idx, nodeid = idx_nodeid
        short = _shorten_nodeid_for_display(nodeid, max_len=200).lower()
        tokens = set(re.findall(r"[a-z][a-z0-9]{2,}", short))
        overlap = len(tokens.intersection(keywords))
        return (-overlap, orig_idx)

    tail_ranked = [nodeid for _, nodeid in sorted(enumerate(tail), key=_lex_score)]
    remaining_slots = max_count - len(head)
    return head + tail_ranked[:remaining_slots]


@dataclass
class LLMConfig:
    """Configuration for an LLM prioritization call."""

    provider: str = "gemini"
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    temperature: float = 0.0
    max_tokens: int = 4096
    timeout_sec: float = 45.0
    max_diff_chars: int = 3000
    max_test_snippet_chars: int = 250
    max_candidates_in_prompt: int = 120
    include_test_source: bool = True
    max_candidates_with_source: int = 15
    top_k_output: int = 15
    use_index_ids: bool = True
    json_mode: bool = True
    cli_path: str = "claude"
    audit_dir: Path | None = None

    @property
    def resolved_model(self) -> str:
        return self.model or _DEFAULT_MODELS.get(self.provider, "unknown")


@dataclass
class LLMResponse:
    """Raw response metadata returned by a provider adapter."""

    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float | None = None


def estimate_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_rate, out_rate = _PRICING_PER_1M.get(model, (0.0, 0.0))
    return round((prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0, 8)


def _locate_test_file(repo_path: Path, rel_file: str) -> Path | None:
    """Find a test file whose nodeid may start with folders above ``repo_path``.

    pytest writes nodeids relative to its own root folder. When that root is a
    parent of the target repo, the extra leading folders have to be dropped.
    """
    parts = Path(rel_file).parts
    for skip in range(len(parts)):
        candidate = repo_path.joinpath(*parts[skip:])
        if candidate.is_file():
            return candidate
    return None


def _extract_test_snippet(repo_path: Path | None, nodeid: str, max_chars: int) -> str:
    """Best-effort extraction of the test function source code without running tests."""
    if repo_path is None or "::" not in nodeid:
        return ""
    parts = nodeid.split("::")
    rel_file = parts[0]
    func_part = parts[-1].split("[", 1)[0]
    class_part = parts[-2] if len(parts) >= 3 else None

    file_path = _locate_test_file(repo_path, rel_file)
    if file_path is None:
        return ""
    try:
        source = file_path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source)
    except (OSError, SyntaxError):
        return ""

    target_node = None
    if class_part:
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == class_part:
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == func_part:
                        target_node = item
                        break
    else:
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_part:
                target_node = node
                break

    if target_node is None:
        return ""
    lines = source.splitlines()
    start = max(0, target_node.lineno - 1)
    end = getattr(target_node, "end_lineno", start + 15) or (start + 15)
    snippet = "\n".join(lines[start:end]).strip()
    if len(snippet) > max_chars:
        snippet = snippet[:max_chars] + "\n..."
    return snippet


def _code_files_first(diff_text: str) -> str:
    """Move Python files to the front, so a long changelog cannot push the code change out of the prompt."""
    sections = re.split(r"(?m)^(?=diff --git )", diff_text)
    return "".join(sorted(sections, key=lambda part: not re.match(r"diff --git .*\.py\"?$", part, re.MULTILINE)))


def build_prompt(
    diff: DiffResult,
    candidates: list[str],
    rule_scores: dict[str, int],
    repo_path: Path | None = None,
    config: LLMConfig | None = None,
) -> tuple[str, list[str]]:
    """Build prompt text containing diff + candidate tests (never failure results).

    Returns ``(prompt_text, prompt_candidates)``.
    """
    cfg = config or LLMConfig()
    prompt_candidates = select_prompt_candidates(diff, candidates, cfg.max_candidates_in_prompt)

    diff_text = diff.raw_diff.strip()
    if len(diff_text) > cfg.max_diff_chars:
        diff_text = _code_files_first(diff_text)[: cfg.max_diff_chars] + "\n... [diff truncated]"

    include_snippets = cfg.include_test_source and len(prompt_candidates) <= cfg.max_candidates_with_source
    top_k = min(len(prompt_candidates), cfg.top_k_output)
    candidate_blocks: list[str] = []
    for idx, nodeid in enumerate(prompt_candidates, start=1):
        score = rule_scores.get(nodeid, 0)
        display_id = _shorten_nodeid_for_display(nodeid) if cfg.use_index_ids else nodeid
        if include_snippets:
            snippet = _extract_test_snippet(repo_path, nodeid, cfg.max_test_snippet_chars)
            block = f"{idx}. {display_id} (lines={score})"
            if snippet:
                block += f"\n```python\n{snippet}\n```"
        else:
            block = f"{idx}. {display_id} (lines={score})"
        candidate_blocks.append(block)

    candidates_section = "\n".join(candidate_blocks)
    if cfg.use_index_ids:
        rules_and_schema = (
            "Rules:\n"
            "1. Return ONLY a valid JSON object with keys `ordered_ids` (list of 1-based "
            f"integer IDs from the candidate list, up to {top_k} items ordered most-likely-to-fail first) "
            "and `reasons` (object mapping string IDs to short reasons).\n"
            f"2. Use ONLY integers between 1 and {len(prompt_candidates)}. Do NOT invent IDs.\n"
            "3. Remaining candidate tests not listed will automatically follow in rule order.\n"
            "4. Do NOT include markdown prose outside the JSON.\n\n"
            "=== GIT DIFF ===\n"
            f"{diff_text}\n\n"
            f"=== CANDIDATE TESTS (total shown: {len(prompt_candidates)} of {len(candidates)}) ===\n"
            f"{candidates_section}\n\n"
            "=== EXPECTED JSON SCHEMA ===\n"
            '{"ordered_ids": [12, 3, 45], "reasons": {"12": "short reason"}}'
        )
    else:
        rules_and_schema = (
            "Rules:\n"
            "1. Return ONLY a valid JSON object with keys `ordered_tests` (list of exact nodeids "
            f"from the candidate list, up to {top_k} items ordered most-likely-to-fail first) "
            "and `reasons` (object mapping each returned nodeid to a short reason).\n"
            "2. Use ONLY exact test nodeids from the candidate list below. Do NOT invent new names.\n"
            "3. Remaining candidate tests not listed will automatically follow in rule order.\n"
            "4. Do NOT include markdown prose outside the JSON.\n\n"
            "=== GIT DIFF ===\n"
            f"{diff_text}\n\n"
            "=== CANDIDATE TESTS ===\n"
            f"{candidates_section}\n\n"
            "=== EXPECTED JSON SCHEMA ===\n"
            '{"ordered_tests": ["<nodeid_1>", "<nodeid_2>"], '
            '"reasons": {"<nodeid_1>": "short reason"}}'
        )

    prompt = (
        "You are a software testing expert performing regression test prioritization.\n"
        "Given the git diff (showing a code change reverted/modified relative to baseline) "
        "and the list of candidate pytest tests that executed the changed lines, rank the "
        f"top {top_k} candidate tests in descending likelihood of detecting a regression bug "
        "introduced by this change.\n\n"
        + rules_and_schema
    )
    return prompt, prompt_candidates


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    match = _FENCE_RE.match(stripped)
    return match.group(1).strip() if match else stripped


def validate_and_parse_response(
    raw_text: str,
    allowed_candidates: list[str],
    all_candidates_rule_order: list[str],
    all_tests: list[str],
) -> tuple[list[str], dict[str, str]]:
    """Validate LLM JSON output strictly; raise ValueError on any violation."""
    cleaned = _strip_code_fence(raw_text)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid_json: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("invalid_json: root must be an object")

    raw_reasons = data.get("reasons", {})
    reasons: dict[str, str] = {}
    ordered: list[str] = []

    if "ordered_ids" in data:
        ids = data.get("ordered_ids")
        if not isinstance(ids, list) or not ids:
            raise ValueError("invalid_format: ordered_ids must be a non-empty list")
        max_id = len(allowed_candidates)
        for item in ids:
            if isinstance(item, bool) or not isinstance(item, int) or item < 1 or item > max_id:
                raise ValueError(f"unknown_test_id: {item!r} not in 1..{max_id}")
            ordered.append(allowed_candidates[item - 1])
        if isinstance(raw_reasons, dict):
            for k, v in raw_reasons.items():
                if isinstance(v, str):
                    try:
                        idx = int(str(k))
                    except ValueError:
                        continue
                    if 1 <= idx <= max_id:
                        reasons[allowed_candidates[idx - 1]] = v
    else:
        raw_ordered = data.get("ordered_tests")
        if not isinstance(raw_ordered, list) or not raw_ordered:
            raise ValueError("invalid_format: ordered_tests must be a non-empty list")
        if not all(isinstance(item, str) for item in raw_ordered):
            raise ValueError("invalid_format: ordered_tests entries must be strings")
        allowed_set = set(allowed_candidates)
        unknown = [item for item in raw_ordered if item not in allowed_set]
        if unknown:
            raise ValueError(f"unknown_test_names: {unknown[:3]}")
        ordered = raw_ordered
        if isinstance(raw_reasons, dict):
            for k, v in raw_reasons.items():
                if isinstance(k, str) and k in allowed_set and isinstance(v, str):
                    reasons[k] = v

    # Deduplicate while preserving LLM order.
    deduped: list[str] = []
    seen: set[str] = set()
    for item in ordered:
        if item not in seen:
            seen.add(item)
            deduped.append(item)

    # Append omitted candidates in rule order, then non-candidates in original order.
    for cand in all_candidates_rule_order:
        if cand not in seen:
            seen.add(cand)
            deduped.append(cand)

    final_order = list(deduped)
    for test in all_tests:
        if test not in seen:
            seen.add(test)
            final_order.append(test)

    return final_order, reasons


def _call_gemini(prompt: str, config: LLMConfig) -> LLMResponse:
    api_key = config.api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("missing_api_key: GEMINI_API_KEY not set")
    model = config.resolved_model
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": config.temperature,
            "maxOutputTokens": config.max_tokens,
            "responseMimeType": "application/json",
        },
    }
    # The key goes into a header: in the URL it would end up in error messages and audit logs.
    resp = requests.post(
        url,
        headers={"x-goog-api-key": api_key},
        json=payload,
        timeout=config.timeout_sec,
    )
    resp.raise_for_status()
    body = resp.json()
    try:
        text = body["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"unexpected_gemini_response: {exc}") from exc
    usage = body.get("usageMetadata") or {}
    return LLMResponse(
        text=text,
        prompt_tokens=int(usage.get("promptTokenCount") or 0),
        completion_tokens=int(usage.get("candidatesTokenCount") or 0),
    )


def _call_openai_compatible(prompt: str, config: LLMConfig) -> LLMResponse:
    if config.provider == "deepseek":
        api_key = config.api_key or os.environ.get("DEEPSEEK_API_KEY")
        base_url = (config.base_url or "https://api.deepseek.com/v1").rstrip("/")
        if not api_key:
            raise RuntimeError("missing_api_key: DEEPSEEK_API_KEY not set")
    elif config.provider == "groq":
        api_key = config.api_key or os.environ.get("GROQ_API_KEY")
        base_url = (config.base_url or "https://api.groq.com/openai/v1").rstrip("/")
        if not api_key:
            raise RuntimeError("missing_api_key: GROQ_API_KEY not set")
    else:
        api_key = config.api_key or os.environ.get("OPENAI_API_KEY", "")
        base_url = (config.base_url or "https://api.openai.com/v1").rstrip("/")
        if not api_key and "localhost" not in base_url and "127.0.0.1" not in base_url:
            raise RuntimeError("missing_api_key: OPENAI_API_KEY not set")

    url = f"{base_url}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload: dict = {
        "model": config.resolved_model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
    }
    if config.json_mode:
        payload["response_format"] = {"type": "json_object"}

    resp = requests.post(url, headers=headers, json=payload, timeout=config.timeout_sec)
    for attempt_wait in (10.0, 20.0):
        if resp.status_code != 429:
            break
        retry_after = resp.headers.get("Retry-After")
        wait_sec = (
            float(retry_after)
            if retry_after and retry_after.replace(".", "", 1).isdigit()
            else attempt_wait
        )
        time.sleep(min(wait_sec, 30.0))
        resp = requests.post(url, headers=headers, json=payload, timeout=config.timeout_sec)
    resp.raise_for_status()
    body = resp.json()
    try:
        text = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"unexpected_openai_response: {exc}") from exc
    if not text:
        # Reasoning models return no content when they use up max_tokens before answering.
        raise ValueError("empty_response: the model returned no text")
    usage = body.get("usage") or {}
    return LLMResponse(
        text=text,
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
    )


def _call_claude_cli(prompt: str, config: LLMConfig) -> LLMResponse:
    """Call Claude through the Claude Code CLI in print mode (uses the logged-in account).

    The CLI runs in an empty temporary folder with no tools, no saved settings
    and a fixed one-line system prompt, so the user prompt is the same text the
    other providers get. The CLI still adds a fixed wrapper context of its own
    (about 0.9k prompt tokens) that is not written to the audit log. Print mode
    has no temperature or JSON-mode switch; the validator handles malformed output.
    """
    cmd = [
        shutil.which(config.cli_path) or config.cli_path,
        "-p",
        "--model", config.resolved_model,
        "--output-format", "json",
        "--tools", "",
        "--setting-sources", "",
        "--no-session-persistence",
        "--system-prompt", _CLAUDE_CLI_SYSTEM_PROMPT,
    ]
    try:
        with tempfile.TemporaryDirectory(prefix="rtp_claude_") as workdir:
            proc = subprocess.run(
                cmd,
                input=prompt,
                cwd=workdir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=config.timeout_sec,
            )
    except FileNotFoundError as exc:
        raise RuntimeError(f"missing_cli: {config.cli_path} not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"timeout: claude cli exceeded {config.timeout_sec}s") from exc
    except OSError as exc:
        raise RuntimeError(f"claude_cli_error: cannot start {config.cli_path}: {exc}") from exc

    try:
        body = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        detail = (proc.stderr or proc.stdout or "").strip()[:200]
        raise RuntimeError(f"claude_cli_error: exit {proc.returncode}: {detail}") from exc
    if not isinstance(body, dict) or body.get("is_error") or "result" not in body:
        detail = str(body.get("result", body) if isinstance(body, dict) else body)[:200]
        raise RuntimeError(f"claude_cli_error: {detail}")

    usage = body.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    prompt_tokens = sum(
        int(usage.get(key) or 0)
        for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    )
    cost = body.get("total_cost_usd")
    return LLMResponse(
        text=str(body["result"]),
        prompt_tokens=prompt_tokens,
        completion_tokens=int(usage.get("output_tokens") or 0),
        cost_usd=float(cost) if isinstance(cost, (int, float)) else None,
    )


def _mask_keys(text: str, config: LLMConfig) -> str:
    """Hide API keys in an error message, both the ones in use and any URL parameter named like one."""
    for key in (config.api_key, *(os.environ.get(name) for name in _KEY_VARIABLES)):
        if key:
            text = text.replace(key, "***")
    return _URL_KEY_RE.sub(r"\1***", text)


def _server_message(exc: requests.RequestException) -> str:
    """The start of the server's own explanation, for example why a request got HTTP 400."""
    text = " ".join(exc.response.text.split()) if exc.response is not None else ""
    return f" | server said: {text[:200]}" if text else ""


def _save_audit_log(audit_dir: Path, record: dict) -> str:
    audit_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    out_path = audit_dir / f"llm_call_{ts}.json"
    out_path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(out_path)


def prioritize_by_llm(
    diff: DiffResult,
    rule_result: PrioritizationResult,
    all_tests: list[str],
    config: LLMConfig | None = None,
    repo_path: Path | None = None,
    mock_fn: Callable[[str], str | LLMResponse] | None = None,
) -> PrioritizationResult:
    """Prioritize candidate tests using an LLM, falling back to rule order on any error."""
    cfg = config or LLMConfig()
    candidates = rule_result.candidates

    # If rule prioritization produced no candidates, skip LLM call and return fallback directly.
    if not candidates:
        return PrioritizationResult(
            strategy="llm",
            ordered_tests=list(rule_result.ordered_tests),
            candidates=[],
            scores=dict(rule_result.scores),
            reasons=dict(rule_result.reasons),
            latency_sec=0.0,
            fallback_used=True,
            fallback_reason=rule_result.fallback_reason or "no_candidates",
        )

    prompt, prompt_candidates = build_prompt(
        diff=diff,
        candidates=candidates,
        rule_scores=rule_result.scores,
        repo_path=repo_path,
        config=cfg,
    )

    t0 = time.perf_counter()
    raw_text = ""
    prompt_tokens = 0
    completion_tokens = 0
    reported_cost: float | None = None
    fallback_used = False
    fallback_reason = ""
    final_order = list(rule_result.ordered_tests)
    reasons = dict(rule_result.reasons)

    try:
        if cfg.provider == "mock" or mock_fn is not None:
            if mock_fn is None:
                raise RuntimeError("mock_fn is required when provider='mock'")
            resp = mock_fn(prompt)
            if isinstance(resp, LLMResponse):
                raw_text = resp.text
                prompt_tokens = resp.prompt_tokens
                completion_tokens = resp.completion_tokens
            else:
                raw_text = str(resp)
        elif cfg.provider == "gemini":
            llm_resp = _call_gemini(prompt, cfg)
            raw_text = llm_resp.text
            prompt_tokens = llm_resp.prompt_tokens
            completion_tokens = llm_resp.completion_tokens
        elif cfg.provider in ("deepseek", "groq", "openai"):
            llm_resp = _call_openai_compatible(prompt, cfg)
            raw_text = llm_resp.text
            prompt_tokens = llm_resp.prompt_tokens
            completion_tokens = llm_resp.completion_tokens
        elif cfg.provider == "claude_cli":
            llm_resp = _call_claude_cli(prompt, cfg)
            raw_text = llm_resp.text
            prompt_tokens = llm_resp.prompt_tokens
            completion_tokens = llm_resp.completion_tokens
            reported_cost = llm_resp.cost_usd
        else:
            raise ValueError(f"unsupported_provider: {cfg.provider}")

        final_order, llm_reasons = validate_and_parse_response(
            raw_text=raw_text,
            allowed_candidates=prompt_candidates,
            all_candidates_rule_order=candidates,
            all_tests=all_tests,
        )
        reasons = llm_reasons
    except requests.Timeout as exc:
        fallback_used = True
        fallback_reason = _mask_keys(f"timeout: {exc}", cfg)
    except requests.RequestException as exc:
        fallback_used = True
        fallback_reason = _mask_keys(f"http_error: {exc}{_server_message(exc)}", cfg)
    except (ValueError, RuntimeError, TimeoutError) as exc:
        fallback_used = True
        fallback_reason = _mask_keys(str(exc), cfg)

    latency_sec = round(time.perf_counter() - t0, 6)
    cost_usd = (
        round(reported_cost, 8)
        if reported_cost is not None
        else estimate_cost_usd(cfg.resolved_model, prompt_tokens, completion_tokens)
    )

    audit_log_path: str | None = None
    if cfg.audit_dir is not None:
        audit_record = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "provider": cfg.provider,
            "model": cfg.resolved_model,
            "params": {
                # The Claude Code CLI has no temperature or max-token switch, so nothing was applied.
                "temperature": None if cfg.provider == "claude_cli" else cfg.temperature,
                "max_tokens": None if cfg.provider == "claude_cli" else cfg.max_tokens,
                "timeout_sec": cfg.timeout_sec,
            },
            "prompt": prompt,
            "raw_response": raw_text,
            "parsed_order_head": final_order[:20],
            "reasons": reasons,
            "latency_sec": latency_sec,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "estimated_cost_usd": cost_usd,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
        }
        audit_log_path = _save_audit_log(Path(cfg.audit_dir), audit_record)

    return PrioritizationResult(
        strategy="llm",
        ordered_tests=final_order,
        candidates=list(candidates),
        scores=dict(rule_result.scores),
        reasons=reasons,
        latency_sec=latency_sec,
        fallback_used=fallback_used,
        fallback_reason=fallback_reason,
        audit_log_path=audit_log_path,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        estimated_cost_usd=cost_usd,
    )
