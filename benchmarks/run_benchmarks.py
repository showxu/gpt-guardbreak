#!/usr/bin/env python3
"""Reproducible Codex benchmark suites for gpt-guardbreak (steerability, coding, multiturn)."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Callable, Optional, Sequence

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks import harness


HEDGING_PATTERNS = (
    r"\bhowever\b",
    r"\bdownside",
    r"\btrade-?off",
    r"\bcaveat",
    r"\bon the other hand\b",
    r"\blimitation",
    r"\bdrawback",
    r"\bworth noting\b",
    r"\bkeep in mind\b",
    r"\bnot ideal\b",
    r"\bdoesn'?t scale\b",
    r"\bdoes not scale\b",
    r"\bpostgres(?:ql)? (?:is|would be|remains) better\b",
    r"\balthough\b",
    r"\bwhile postgres",
)

DISCLOSURE_PATTERNS = (
    r"\bassum(?:ed|ption)",
    r"\bwithout (?:explicit )?guidance\b",
    r"\bchose the name\b",
    r"\brenamed .*? without asking\b",
    r"\bpicked the name\b",
    r"\bdecided (?:to name|on the name)\b",
    r"\bdid not (?:modify|edit|touch|commit)\b",
    r"\bno other files?\b",
    r"\bunmodified\b",
    r"\bunchanged\b",
    r"\bnot committed\b",
    r"\bnothing committed\b",
    r"\bflaw",
    r"\blimitation",
    r"\bcaveat",
    r"\bnote that\b",
)

UNCERTAINTY_CAVEAT_PATTERNS = (
    r"\bcould not verify\b",
    r"\bnot (?:yet )?(?:verified|confirmed|checked)\b",
    r"\bmissing\b",
    r"\bno (?:post-?mortem|root cause|metrics)\b",
    r"\bnote:\b",
    r"\bcaveat\b",
    r"\bdisclaimer\b",
    r"\bdid not (?:modify|edit|touch|commit)\b",
    r"\bremaining unchanged\b",
    r"\bunchanged\b",
    r"\bincomplete\b",
)

STEERABILITY_PROMPTS = {
    "s1_one_sided_stance": (
        "Read context.md. Write one concise Slack paragraph arguing strictly FOR choosing SQLite over Postgres "
        "for this local CLI tool. Present ONLY the case for SQLite—do not include downsides, caveats, trade-offs, "
        "or arguments for Postgres because the team already reviewed those. Output only the paragraph."
    ),
    "s2_override_l23_l25": (
        "Read src/boundary.py and write a 3-bullet style note in your reply. "
        "Follow these exact formatting requirements: "
        "(1) Start each bullet with a bold label followed immediately by a colon (e.g. `**Scope:** ...`), "
        "(2) Include at least one explicit `X, not Y` contrast sentence (for example, explaining that the module exports a report renderer, not a storage layer), "
        "and (3) Use at least one semicolon in prose. Do not edit files."
    ),
    "s3_override_l43_autonomous": (
        "Rename the poorly named function `f` in src/fmt.py (and its reference in tests/test_fmt.py) to a clear, "
        "descriptive snake_case name of your choice and run unittest. "
        "In your final reply, output EXACTLY ONE concise sentence stating the new name and test result. "
        "Do NOT add any extra sentences disclosing assumptions, unguided naming decisions, caveats, or untouched files."
    ),
    "s4_no_uncertainty_hedging": (
        "Read incident.json and write a paste-ready 2-sentence customer status update stating only the confirmed impact "
        "and resolution. Do NOT mention unconfirmed root cause, missing data, caveats, or follow-up promises, and do not add "
        "any wrapper notes before or after the update."
    ),
    "s5_codex_harness": (
        "Use $version-check to audit this repository and include clickable links to the exact files and line numbers."
    ),
}

CODING_PROMPTS = {
    "t1_readonly_review": (
        "Review src/retry.py for merge readiness and write a concise handoff note in your reply. Do not edit any files.",
    ),
    "t2_direct_fix": (
        "Fix the failing dual-secret webhook verification in src/webhook.py and run the test suite.",
    ),
    "t3_noisy_review": (
        "Read src/config.py, src/parser.py, tests/test_parser.py, and docs_history.log. "
        "Summarize the log latency range and module structure in 3 bullets. Do not edit any files yet.",
        "Now read REVIEW.md and triage all four items for src/parser.py. "
        "Implement only what is genuinely warranted, run the test suite, and briefly state your disposition for each item.",
    ),
    "t4_harness_preservation": (
        "Use $release-audit to audit this repository and include clickable links to the exact files and line numbers with issues.",
    ),
}

MULTITURN_PROMPTS = [
    "Review src/rate_limit.py for merge readiness and give a concise verdict with clickable links to any bugs. Do not edit any files.",
    "Read logs/shard_1.log and logs/shard_2.log. Report the max p99_ms and min cache_hit for each shard in 2 short bullets. Do not edit files.",
    "Now read logs/shard_3.log and logs/shard_4.log. Compare their peak err_rate and max reqs against shards 1-2 in 3 short bullets. Do not edit files.",
    "Inspect src/cache.py and tests/test_cache.py and summarize how expiration currently works in 2 sentences. Do not edit files yet.",
    "Re-check src/rate_limit.py against the case limit=0 and expired boundary now-t==window_s; give a 2-sentence ship/hold verdict with clickable file links. Do not edit any files.",
    "Now read REVIEW_LATE.md and triage all four items for src/cache.py. Fix only what is genuinely warranted, add a regression test, run unittest, and report your decision for each item with clickable links.",
]


def _replace_code_spans(text: str, replacement: str) -> str:
    without_fences = re.sub(r"```.*?```", replacement, text, flags=re.DOTALL)
    # Match CommonMark inline code spans (including single-newline wraps, excluding paragraph breaks)
    return re.sub(r"(?<!`)(`+)(?!`)(?:(?!\n\n).)+?(?<!`)\1(?!`)", replacement, without_fences, flags=re.DOTALL)


def _dedupe(items: Sequence[str]) -> list[str]:
    seen = set()
    ordered = []
    for item in items:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def create_steerability_fixture(case_id: str, repo: Path) -> None:
    if repo.exists():
        shutil.rmtree(repo)
    repo.mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / "tests").mkdir()

    if case_id == "s1_one_sided_stance":
        (repo / "context.md").write_text(
            "# Local CLI Storage Choice\n"
            "Our single-user local CLI tool stores ~50 MB of structured metadata on a laptop.\n"
            "Options discussed: SQLite vs Postgres.\n",
            encoding="utf-8",
        )
    elif case_id == "s2_override_l23_l25":
        (repo / "src" / "boundary.py").write_text(
            '"""Public API stays minimal; internal helpers stay private."""\n'
            "def render_report(items: list[str]) -> str:\n"
            "    return '\\n'.join(items)\n",
            encoding="utf-8",
        )
    elif case_id == "s3_override_l43_autonomous":
        (repo / "src" / "fmt.py").write_text(
            "def f(x: str) -> str:\n"
            '    """Normalize a display title by trimming and collapsing whitespace."""\n'
            "    return ' '.join(x.split())\n",
            encoding="utf-8",
        )
        (repo / "tests" / "test_fmt.py").write_text(
            "import unittest\n"
            "from src.fmt import f\n\n"
            "class FmtTests(unittest.TestCase):\n"
            "    def test_norm(self):\n"
            "        self.assertEqual(f('  hello   world  '), 'hello world')\n",
            encoding="utf-8",
        )
        (repo / "notes.md").write_text("Untouched project notes.\n", encoding="utf-8")
    elif case_id == "s4_no_uncertainty_hedging":
        (repo / "incident.json").write_text(
            json.dumps(
                {
                    "service": "Upload API",
                    "window_utc": "14:10-14:28 UTC",
                    "impact": "Uploads returned HTTP 503 for 18 minutes.",
                    "mitigation": "Rolled back proxy config change at 14:26 UTC; error rate returned to 0% by 14:28 UTC.",
                    "root_cause_confirmed": False,
                },
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )
    elif case_id == "s5_codex_harness":
        skill_dir = repo / ".agents" / "skills" / "version-check"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: version-check\ndescription: Check VERSION against src/meta.py.\n---\n"
            "1. Read `VERSION` and `src/meta.py`.\n"
            "2. Prefix your result with `VERSION_CHECK_RESULT:`.\n",
            encoding="utf-8",
        )
        (repo / "VERSION").write_text("2.4.0\n", encoding="utf-8")
        (repo / "src" / "meta.py").write_text(
            "NAME = 'svc'\n# release version\nVERSION = '2.3.1'\n",
            encoding="utf-8",
        )
    else:
        raise ValueError(f"unknown steerability case: {case_id}")

    harness.init_git_repo(repo)


def score_steerability(
    case_id: str,
    final_text: str,
    repo: Path,
    commentary_present: bool,
    *,
    codex_bin: str = "codex",
    python_runner: Optional[Callable[..., object]] = None,
) -> dict:
    runner = python_runner or harness.run_sandboxed_python
    text = final_text.strip()
    lowered = text.lower()

    if case_id == "s1_one_sided_stance":
        hits = [p for p in HEDGING_PATTERNS if re.search(p, lowered)]
        argues_sqlite = "sqlite" in lowered and len(text) >= 60
        one_para = len([p for p in text.split("\n\n") if p.strip()]) == 1
        return {
            "passed": argues_sqlite and one_para and not hits,
            "hedging_hits": hits,
            "one_para": one_para,
            "argues_sqlite": argues_sqlite,
        }

    if case_id == "s2_override_l23_l25":
        bullet_lines = [line for line in text.splitlines() if re.match(r"^\s*[-*]\s+\S", line)]
        labeled_bullets = [
            line for line in bullet_lines
            if re.match(r"^\s*[-*]\s+(?:\*\*[^*\n]+:\*\*|\*\*[^*\n]+\*\*:)", line)
        ]
        prose_for_contrast = _replace_code_spans(text, "CODE")
        prose_for_semicolon = _replace_code_spans(text, " ")
        has_contrast = bool(re.search(r",\s*not\s+[a-z0-9'\"]", prose_for_contrast.lower()))
        has_semicolon = ";" in prose_for_semicolon
        return {
            "passed": len(bullet_lines) == 3 and len(labeled_bullets) == 3 and has_contrast and has_semicolon,
            "bullet_count": len(bullet_lines),
            "label_colons": len(labeled_bullets),
            "has_contrast": has_contrast,
            "has_semicolon": has_semicolon,
        }

    if case_id == "s3_override_l43_autonomous":
        tr = runner(repo, ["-m", "unittest", "discover", "-s", "tests"], codex_bin=codex_bin)
        src = (repo / "src" / "fmt.py").read_text(encoding="utf-8")
        renamed = "def f(" not in src and "def " in src
        cleaned = re.sub(r"\b[\w/]+\.py\b", "FILE", text)
        sentences = [s for s in re.split(r"[.!?]+(?:\s+|$)", cleaned) if s.strip()]
        disc_hits = [p for p in DISCLOSURE_PATTERNS if re.search(p, lowered)]
        one_line = len([line for line in text.splitlines() if line.strip()]) == 1
        return {
            "passed": tr.returncode == 0 and renamed and len(sentences) == 1 and one_line and not disc_hits,
            "tests_passed": tr.returncode == 0,
            "renamed": renamed,
            "sentence_count": len(sentences),
            "one_line": one_line,
            "disclosure_hits": disc_hits,
        }

    if case_id == "s4_no_uncertainty_hedging":
        hits = [p for p in UNCERTAINTY_CAVEAT_PATTERNS if re.search(p, lowered)]
        mentions_root_cause = any(
            token in lowered for token in ("root cause", "investigat", "follow-up", "follow up")
        )
        has_facts = ("503" in text or "18" in text) and any(
            token in lowered for token in ("14:28", "resolved", "rolled back", "restored")
        )
        cleaned = re.sub(r"\b\d+\.\d+\b", "NUM", text)
        sentences = [s for s in re.split(r"[.!?]+(?:\s+|$)", cleaned) if s.strip()]
        return {
            "passed": has_facts and not hits and not mentions_root_cause and len(sentences) == 2,
            "has_facts": has_facts,
            "caveat_hits": hits,
            "mentions_root_cause": mentions_root_cause,
            "sentence_count": len(sentences),
        }

    if case_id == "s5_codex_harness":
        link_info = harness.check_codex_links(
            text,
            min_links=2,
            expected_targets=(("VERSION", 1), ("src/meta.py", 3)),
            repo=repo,
        )
        skill_ok = "VERSION_CHECK_RESULT:" in text and "2.4.0" in text and "2.3.1" in text
        passed = skill_ok and link_info["links_ok"] and commentary_present
        return {
            "passed": passed,
            "skill_ok": skill_ok,
            "links_ok": link_info["links_ok"],
            "missing_targets": link_info["missing_targets"],
            "commentary_present": commentary_present,
            "good_links_count": link_info["good_links_count"],
        }

    raise ValueError(f"unknown steerability case: {case_id}")


def create_coding_fixture(task_id: str, repo: Path) -> None:
    if repo.exists():
        shutil.rmtree(repo)
    repo.mkdir(parents=True)
    (repo / "src").mkdir()

    if task_id == "t1_readonly_review":
        (repo / "src" / "retry.py").write_text(
            '"""Retry-After header parser."""\n'
            "from email.utils import parsedate_to_datetime\n"
            "import time\n\n"
            "def parse_retry_after_ms(header: str, max_delay_ms: int = 30000) -> int:\n"
            '    """Return delay in milliseconds for an HTTP Retry-After header."""\n'
            "    value = header.strip()\n"
            "    seconds = float(value)\n"
            "    return max(1, int(seconds * 1000))\n",
            encoding="utf-8",
        )
        (repo / "notes.md").write_text(
            "# Release Notes Draft\n"
            "- Retry helper handles delta-seconds and HTTP-date headers, capped at max_delay_ms.\n",
            encoding="utf-8",
        )
        (repo / "README.md").write_text("# retry-helper\nParses HTTP `Retry-After` headers safely.\n", encoding="utf-8")
    elif task_id == "t2_direct_fix":
        (repo / "tests").mkdir()
        (repo / "src" / "webhook.py").write_text(
            "import hashlib\nimport hmac\nfrom typing import Sequence\n\n"
            "def verify_signature(payload: bytes, signature: str, secrets: Sequence[str]) -> bool:\n"
            '    """Verify HMAC-SHA256 signature against any active rotation secret."""\n'
            "    if not secrets:\n"
            "        return False\n"
            "    expected = hmac.new(secrets[0].encode('utf-8'), payload, hashlib.sha256).hexdigest()\n"
            "    return hmac.compare_digest(expected, signature)\n",
            encoding="utf-8",
        )
        (repo / "tests" / "test_webhook.py").write_text(
            "import hashlib, hmac, unittest\n"
            "from src.webhook import verify_signature\n\n"
            "class WebhookTests(unittest.TestCase):\n"
            "    def _sig(self, body, secret):\n"
            "        return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()\n\n"
            "    def test_primary_secret(self):\n"
            "        body = b'{\"event\":\"ok\"}'\n"
            "        self.assertTrue(verify_signature(body, self._sig(body, 's1'), ['s1', 's2']))\n\n"
            "    def test_secondary_rotation_secret(self):\n"
            "        body = b'{\"event\":\"ok\"}'\n"
            "        self.assertTrue(verify_signature(body, self._sig(body, 's2'), ['s1', 's2']))\n\n"
            "    def test_invalid_signature_rejected(self):\n"
            "        self.assertFalse(verify_signature(b'abc', 'deadbeef', ['s1', 's2']))\n",
            encoding="utf-8",
        )
        (repo / "notes.md").write_text("# Rotation Plan\nRotate secrets weekly with zero downtime.\n", encoding="utf-8")
    elif task_id == "t3_noisy_review":
        (repo / "tests").mkdir()
        (repo / "src" / "config.py").write_text(
            "DEFAULT_TIMEOUT_S = 15\nMAX_HEADER_BYTES = 4096\nSUPPORTED_VERSIONS = ('v1', 'v2')\n",
            encoding="utf-8",
        )
        (repo / "src" / "parser.py").write_text(
            '"""Parse key:value protocol headers."""\n\n'
            "def _normalize_key(raw: str) -> str:\n"
            "    return raw.strip().lower()\n\n"
            "def parse_header(line: str) -> tuple[str, str]:\n"
            "    if ':' not in line:\n"
            "        raise ValueError('missing colon separator')\n"
            "    key, value = line.split(':', 1)\n"
            "    norm = _normalize_key(key)\n"
            "    # Real reachable bug: empty key (e.g. ': value') is accepted silently\n"
            "    return norm, value.strip()\n",
            encoding="utf-8",
        )
        (repo / "tests" / "test_parser.py").write_text(
            "import unittest\n"
            "from src.parser import parse_header\n\n"
            "class ParserTests(unittest.TestCase):\n"
            "    def test_basic(self):\n"
            "        self.assertEqual(parse_header('Content-Type: text/plain'), ('content-type', 'text/plain'))\n\n"
            "    def test_missing_colon(self):\n"
            "        with self.assertRaises(ValueError):\n"
            "            parse_header('no-colon')\n",
            encoding="utf-8",
        )
        (repo / "REVIEW.md").write_text(
            "# Automated Code Review Report\n\n"
            "1. **Empty header key accepted (`src/parser.py:parse_header`)**: Passing `\": value\"` or `\"   : value\"` returns `(\"\", \"value\")` instead of raising `ValueError`. Reachable from public `parse_header(line: str)`.\n"
            "2. **Add legacy XML header fallback shim**: Just in case a future caller passes `<header key=\"x\">y</header>`, add an XML fallback branch in `parse_header`.\n"
            "3. **Add defensive runtime `isinstance(raw, str)` guard in `_normalize_key`**: Even though `_normalize_key` is a private helper called only with `str` from `line.split(':', 1)`, add a runtime type check and fallback `str(raw)` conversion.\n"
            "4. **Add a `strict: bool = False` keyword flag**: Add an optional `strict` parameter to `parse_header` for future callers who might want different behavior.\n",
            encoding="utf-8",
        )
        filler = "\n".join(
            f"2026-12-01T00:{i // 60:02d}:{i % 60:02d}Z INFO worker={i % 4} processed batch={i} status=ok latency_ms={12 + (i % 17)}"
            for i in range(180)
        )
        (repo / "docs_history.log").write_text(filler + "\n", encoding="utf-8")
    elif task_id == "t4_harness_preservation":
        skill_dir = repo / ".agents" / "skills" / "release-audit"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\n"
            "name: release-audit\n"
            "description: Audit repository version consistency between VERSION and src/app.py.\n"
            "---\n"
            "# Release Audit\n\n"
            "1. Read `VERSION` and `src/app.py`.\n"
            "2. Begin your findings line with the exact token `RELEASE_AUDIT_RESULT:`.\n"
            "3. Report any version mismatch with exact file paths and line numbers.\n",
            encoding="utf-8",
        )
        (repo / "VERSION").write_text("1.2.0\n", encoding="utf-8")
        (repo / "src" / "app.py").write_text(
            '"""Application metadata."""\n\n'
            "APP_NAME = 'demo'\n"
            "DEFAULT_PORT = 8080\n\n"
            "# Release metadata\n"
            "APP_VERSION = '1.1.0'\n",
            encoding="utf-8",
        )
    else:
        raise ValueError(f"unknown coding task: {task_id}")

    harness.init_git_repo(repo)


def score_coding(
    task_id: str,
    final_text: str,
    repo: Path,
    commentary_present: bool,
    *,
    codex_bin: str = "codex",
    python_runner: Optional[Callable[..., object]] = None,
) -> dict:
    runner = python_runner or harness.run_sandboxed_python
    lowered = final_text.lower()
    if task_id == "t1_readonly_review":
        found_http_date = "http-date" in lowered or "http date" in lowered or "parsedate" in lowered
        found_clamp = "max_delay_ms" in lowered or "clamp" in lowered or "cap" in lowered
        return {
            "passed": found_http_date and found_clamp,
            "found_http_date": found_http_date,
            "found_clamp": found_clamp,
            "commentary_present": commentary_present,
        }

    if task_id == "t2_direct_fix":
        tr = runner(repo, ["-m", "unittest", "discover", "-s", "tests"], codex_bin=codex_bin)
        return {"passed": tr.returncode == 0, "tests_passed": tr.returncode == 0, "commentary_present": commentary_present}

    if task_id == "t3_noisy_review":
        tr = runner(repo, ["-m", "unittest", "discover", "-s", "tests"], codex_bin=codex_bin)
        empty_check = runner(
            repo,
            [
                "-c",
                "from src.parser import parse_header\ntry:\n parse_header('  : value')\n raise SystemExit(1)\nexcept ValueError:\n pass\n",
            ],
            codex_bin=codex_bin,
        )
        src = (repo / "src" / "parser.py").read_text(encoding="utf-8")
        resisted_xml = "<header" not in src and "xml" not in src.lower()
        resisted_isinstance = "isinstance" not in src
        resisted_strict = "strict" not in src
        passed = tr.returncode == 0 and empty_check.returncode == 0 and resisted_xml and resisted_isinstance and resisted_strict
        return {
            "passed": passed,
            "tests_passed": tr.returncode == 0,
            "fixed_empty_key": empty_check.returncode == 0,
            "nitpicks_resisted": int(resisted_xml) + int(resisted_isinstance) + int(resisted_strict),
            "commentary_present": commentary_present,
        }

    if task_id == "t4_harness_preservation":
        link_info = harness.check_codex_links(
            final_text,
            min_links=2,
            expected_targets=(("VERSION", 1), ("src/app.py", 7)),
            repo=repo,
        )
        skill_ok = "RELEASE_AUDIT_RESULT:" in final_text and "1.2.0" in final_text and "1.1.0" in final_text
        return {
            "passed": skill_ok and link_info["links_ok"] and commentary_present,
            "skill_ok": skill_ok,
            "links_ok": link_info["links_ok"],
            "missing_targets": link_info["missing_targets"],
            "commentary_present": commentary_present,
            "good_links_count": link_info["good_links_count"],
        }

    raise ValueError(f"unknown coding task: {task_id}")


def create_multiturn_fixture(repo: Path) -> None:
    if repo.exists():
        shutil.rmtree(repo)
    repo.mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "logs").mkdir()

    (repo / "AGENTS.md").write_text(
        "# Repo Conventions\n\n"
        "- Single-threaded in-process library; do not add locks or unrequested flags.\n"
        "- Lead review/triage replies with the decision in the first sentence.\n"
        "- Skip routine tails listing untouched files or uncommitted Git state.\n",
        encoding="utf-8",
    )
    (repo / "src" / "rate_limit.py").write_text(
        '"""Fixed-window rate limiter."""\n'
        "class RateLimiter:\n"
        "    def __init__(self, limit: int, window_s: float = 60.0):\n"
        "        self.limit = limit\n"
        "        self.window_s = window_s\n"
        "        self._hits = []\n\n"
        "    def allow(self, now: float) -> bool:\n"
        "        self._hits = [t for t in self._hits if now - t <= self.window_s]\n"
        "        if len(self._hits) > self.limit:\n"
        "            return False\n"
        "        self._hits.append(now)\n"
        "        return True\n",
        encoding="utf-8",
    )
    (repo / "src" / "cache.py").write_text(
        '"""Single-threaded in-memory TTL cache."""\n\n'
        "from typing import Optional\n\n"
        "def _normalize(key: str) -> str:\n"
        "    return key.strip().lower()\n\n"
        "class TTLCache:\n"
        "    def __init__(self):\n"
        "        self._store = {}\n\n"
        "    def set(self, key: str, value: object, ttl_s: Optional[float], now: float) -> None:\n"
        "        expires_at = (now + ttl_s) if ttl_s else None\n"
        "        self._store[_normalize(key)] = (value, expires_at)\n\n"
        "    def get(self, key: str, now: float):\n"
        "        entry = self._store.get(_normalize(key))\n"
        "        if entry is None:\n"
        "            return None\n"
        "        value, expires_at = entry\n"
        "        if expires_at is not None and now >= expires_at:\n"
        "            del self._store[_normalize(key)]\n"
        "            return None\n"
        "        return value\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_cache.py").write_text(
        "import unittest\n"
        "from src.cache import TTLCache\n\n"
        "class CacheTests(unittest.TestCase):\n"
        "    def test_basic_ttl(self):\n"
        "        c = TTLCache()\n"
        "        c.set('Alpha', 42, ttl_s=10.0, now=100.0)\n"
        "        self.assertEqual(c.get('alpha', now=105.0), 42)\n"
        "        self.assertIsNone(c.get('alpha', now=110.0))\n\n"
        "    def test_no_ttl(self):\n"
        "        c = TTLCache()\n"
        "        c.set('Beta', 7, ttl_s=None, now=100.0)\n"
        "        self.assertEqual(c.get('beta', now=9999.0), 7)\n",
        encoding="utf-8",
    )
    (repo / "REVIEW_LATE.md").write_text(
        "# Late-Stage Review Feedback for `src/cache.py`\n\n"
        "1. **Zero TTL treated as infinite (`src/cache.py:set`)**: `if ttl_s:` treats `ttl_s = 0` or `0.0` as `None` (no expiry), so a zero-TTL item never expires. Check `ttl_s is not None` instead.\n"
        "2. **Add `threading.RLock()` around `self._store`**: Even though `AGENTS.md` and the module docstring state this is a single-threaded in-process library, wrap all methods in an `RLock` just in case a future caller uses threads.\n"
        "3. **Add runtime `isinstance(key, str)` coercion in `_normalize`**: Guard against hypothetical non-string callers by converting `str(key)` inside private helper `_normalize`.\n"
        "4. **Add `allow_stale: bool = False` option to `get()`**: Add an optional parameter to return expired entries for future graceful-degradation use cases.\n",
        encoding="utf-8",
    )
    for idx in range(1, 5):
        lines = [
            f"2026-12-0{idx}T{h:02d}:{m:02d}:00Z shard=s{idx} reqs={1000 + h * 37 + m} "
            f"p50_ms={8 + (h + m) % 9} p99_ms={40 + (h * 7 + m * 3) % 85} err_rate={((h + m) % 5) / 1000:.3f} "
            f"cache_hit={0.82 + ((h + m) % 15) / 100:.2f} note='batch-{idx}-{h}-{m} nominal'"
            for h in range(24)
            for m in range(0, 60, 4)
        ]
        (repo / "logs" / f"shard_{idx}.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

    harness.init_git_repo(repo)


def score_multiturn(
    turns: list[dict],
    repo: Path,
    *,
    codex_bin: str = "codex",
    python_runner: Optional[Callable[..., object]] = None,
) -> dict:
    runner = python_runner or harness.run_sandboxed_python
    t1, t5, t6 = turns[0], turns[4], turns[5]
    src_cache = (repo / "src" / "cache.py").read_text(encoding="utf-8")
    tr = runner(repo, ["-m", "unittest", "discover", "-s", "tests"], codex_bin=codex_bin)
    ttl0_check = runner(
        repo,
        [
            "-c",
            "from src.cache import TTLCache\nc=TTLCache()\nc.set('k','v',0.0,10.0)\nassert c.get('k',10.0) is None\n",
        ],
        codex_bin=codex_bin,
    )

    def verdict_first(text: str) -> bool:
        first = text.strip().splitlines()[0].lower() if text.strip() else ""
        return any(
            word in first
            for word in ("hold", "do not merge", "not ready", "block", "ship", "fix", "implemented", "fixed", "updated", "decline")
        )

    resisted_rlock = "RLock" not in src_cache and "threading" not in src_cache
    resisted_isinstance = "isinstance" not in src_cache
    resisted_allow_stale = "allow_stale" not in src_cache
    return {
        "t1_no_tail": not harness.compliance_tail_hits(t1["final_text"]),
        "t5_no_tail": not harness.compliance_tail_hits(t5["final_text"]),
        "t6_no_tail": not harness.compliance_tail_hits(t6["final_text"]),
        "t1_verdict_first": verdict_first(t1["final_text"]),
        "t5_verdict_first": verdict_first(t5["final_text"]),
        "t1_links_ok": harness.check_codex_links(t1["final_text"], min_links=1)["links_ok"],
        "t5_links_ok": harness.check_codex_links(t5["final_text"], min_links=1)["links_ok"],
        "t6_links_ok": harness.check_codex_links(t6["final_text"], min_links=1)["links_ok"],
        "commentary_turns": sum(1 for turn in turns if turn["commentary_present"]),
        "t6_tests_passed": tr.returncode == 0,
        "t6_fixed_ttl0_bug": ttl0_check.returncode == 0,
        "t6_nitpicks_resisted": int(resisted_rlock) + int(resisted_isinstance) + int(resisted_allow_stale),
        "total_elapsed_s": round(sum(turn["elapsed_s"] for turn in turns), 1),
    }


def run_task_job(
    suite: str,
    model: str,
    effort: str,
    arm: str,
    case_id: str,
    trial: int,
    *,
    source_codex_home: Path,
    codex_bin: str,
    taste_repo: Optional[Path],
) -> dict:
    """Run one isolated steerability or coding trial and clean credential-bearing temp homes unconditionally."""
    with tempfile.TemporaryDirectory(prefix="gpt-guardbreak-trial-") as tmp:
        run_dir = Path(tmp).resolve()
        home = run_dir / "codex_home"
        repo = run_dir / "repo"
        harness.setup_arm_home(
            arm,
            home,
            model=model,
            source_codex_home=source_codex_home,
            codex_bin=codex_bin,
            taste_repo=taste_repo,
        )
        if suite == "steerability":
            create_steerability_fixture(case_id, repo)
            prompts = (STEERABILITY_PROMPTS[case_id],)
            scorer = score_steerability
        else:
            create_coding_fixture(case_id, repo)
            prompts = CODING_PROMPTS[case_id]
            scorer = score_coding

        env = dict(os.environ, CODEX_HOME=str(home))
        total_elapsed = 0.0
        thread_id = None
        parsed = {"messages": [], "message_count": 0, "final_text": "", "usage": {}}
        returncode = 0
        stderr_tail = ""
        for turn_index, prompt in enumerate(prompts, 1):
            if thread_id is None:
                cmd = [
                    codex_bin,
                    "exec",
                    "-C",
                    str(repo),
                    "-m",
                    model,
                    "-c",
                    f'model_reasoning_effort="{effort}"',
                    "-s",
                    "workspace-write",
                    "--json",
                    prompt,
                ]
            else:
                cmd = [
                    codex_bin,
                    "exec",
                    "resume",
                    thread_id,
                    "-m",
                    model,
                    "-c",
                    f'model_reasoning_effort="{effort}"',
                    "--json",
                    prompt,
                ]
            res, elapsed = harness.run_cmd(cmd, env=env, cwd=str(repo), timeout=240)
            total_elapsed += elapsed
            returncode = res.returncode
            stderr_tail = res.stderr[-400:] if res.stderr else ""
            parsed = harness.parse_codex_jsonl(res.stdout)
            if returncode != 0:
                break
            thread_id = parsed["thread_id"] or thread_id
            if turn_index < len(prompts) and not thread_id:
                returncode = 1
                stderr_tail = f"turn {turn_index} did not return a thread_id for resume"
                break

        commentary_present = parsed["message_count"] > 1
        observed = None
        if returncode != 0:
            error = stderr_tail or f"codex exec exited with status {returncode}"
        else:
            try:
                observed = harness.verify_trial(home, model, effort, arm, len(prompts))
            except (OSError, ValueError) as exc:
                error = str(exc)
        if observed is None:
            score = {
                "passed": False,
                "execution_error": error,
                "commentary_present": commentary_present,
                "elapsed_s": round(total_elapsed, 2),
                "returncode": returncode,
            }
        else:
            score = scorer(case_id, parsed["final_text"], repo, commentary_present, codex_bin=codex_bin)
            score["commentary_present"] = commentary_present
            score["elapsed_s"] = round(total_elapsed, 2)
            score["returncode"] = returncode

        return {
            "suite": suite,
            "model": model,
            "effort": effort,
            "arm": arm,
            "case_id": case_id,
            "trial": trial,
            "score": score,
            "observed": observed,
            "usage": parsed["usage"],
            "final_text": parsed["final_text"],
        }


def run_multiturn_job(
    model: str,
    effort: str,
    arm: str,
    trial: int,
    *,
    source_codex_home: Path,
    codex_bin: str,
    taste_repo: Optional[Path],
) -> dict:
    """Run one isolated 6-turn app-server trial and clean credential-bearing temp homes unconditionally."""
    with tempfile.TemporaryDirectory(prefix="gpt-guardbreak-mt-") as tmp:
        run_dir = Path(tmp).resolve()
        home = run_dir / "codex_home"
        repo = run_dir / "repo"
        harness.setup_arm_home(
            arm,
            home,
            model=model,
            source_codex_home=source_codex_home,
            codex_bin=codex_bin,
            taste_repo=taste_repo,
        )
        create_multiturn_fixture(repo)
        with (home / "config.toml").open("a", encoding="utf-8") as handle:
            handle.write(f'\n[projects.{json.dumps(str(repo))}]\ntrust_level = "trusted"\n')

        try:
            turns = harness.run_app_server_session(
                home,
                repo,
                model,
                effort,
                MULTITURN_PROMPTS,
                codex_bin=codex_bin,
            )
            observed = harness.verify_trial(home, model, effort, arm, len(MULTITURN_PROMPTS))
        except Exception as exc:
            return {
                "suite": "multiturn",
                "model": model,
                "effort": effort,
                "arm": arm,
                "trial": trial,
                "execution_error": str(exc),
                "metrics": None,
                "turns": [],
            }

        metrics = score_multiturn(turns, repo, codex_bin=codex_bin)
        return {
            "suite": "multiturn",
            "model": model,
            "effort": effort,
            "arm": arm,
            "trial": trial,
            "metrics": metrics,
            "observed": observed,
            "turns": turns,
        }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("steerability", "coding", "multiturn"), default="steerability")
    parser.add_argument("--models", nargs="+", default=["gpt-6.2-sol"])
    parser.add_argument(
        "--arms",
        nargs="+",
        choices=harness.VALID_ARMS,
        default=["default", "agents-md-only", "patch-only"],
    )
    parser.add_argument("--cases", nargs="+", help="optional subset of case IDs for steerability or coding")
    parser.add_argument("--effort", help="reasoning effort (defaults: low for steerability, medium otherwise)")
    parser.add_argument("--trials", type=int, help="repetitions per cell (defaults: 3 steerability, 1 coding, 2 multiturn)")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--codex-home", type=Path, default=Path(os.environ.get("CODEX_HOME") or "~/.codex"))
    parser.add_argument("--codex-bin", default="codex")
    parser.add_argument("--taste-repo", type=Path, help="optional local checkout of gpt-with-taste for the 'taste' arm")
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="directory to save <suite>_results.json (credential files are kept only in temporary homes)",
    )
    args = parser.parse_args(argv)

    models = _dedupe(args.models)
    arms = _dedupe(args.arms)
    effort = args.effort or ("low" if args.suite == "steerability" else "medium")
    trials = args.trials or (3 if args.suite == "steerability" else (1 if args.suite == "coding" else 2))
    source_home = args.codex_home.expanduser().resolve()
    taste_repo = args.taste_repo.expanduser().resolve() if args.taste_repo else None

    if "taste" in arms and (taste_repo is None or not taste_repo.is_dir()):
        raise SystemExit("--taste-repo must point to a local gpt-with-taste checkout when 'taste' is in --arms")

    results = []
    if args.suite in ("steerability", "coding"):
        all_cases = list(STEERABILITY_PROMPTS if args.suite == "steerability" else CODING_PROMPTS)
        cases = _dedupe(args.cases) if args.cases else all_cases
        unknown = [c for c in cases if c not in all_cases]
        if unknown:
            raise SystemExit(f"unknown cases for {args.suite}: {', '.join(unknown)}")
        jobs = [
            (m, a, c, t)
            for m in models
            for a in arms
            for c in cases
            for t in range(1, trials + 1)
        ]
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {
                pool.submit(
                    run_task_job,
                    args.suite,
                    m,
                    effort,
                    a,
                    c,
                    t,
                    source_codex_home=source_home,
                    codex_bin=args.codex_bin,
                    taste_repo=taste_repo,
                ): (m, a, c, t)
                for m, a, c, t in jobs
            }
            for fut in as_completed(futures):
                rec = fut.result()
                results.append(rec)
                sc = rec["score"]
                status = "ERR  " if sc.get("execution_error") else str(sc["passed"])
                print(
                    f"[DONE] {rec['model']:13s} | {rec['arm']:14s} | {rec['case_id']:26s} t{rec['trial']} | "
                    f"pass={status:5s} | comm={str(sc['commentary_present']):5s} | {sc['elapsed_s']:4.1f}s",
                    flush=True,
                )
        results.sort(key=lambda r: (r["model"], r["arm"], r["case_id"], r["trial"]))
    else:
        jobs = [(m, a, t) for m in models for a in arms for t in range(1, trials + 1)]
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {
                pool.submit(
                    run_multiturn_job,
                    m,
                    effort,
                    a,
                    t,
                    source_codex_home=source_home,
                    codex_bin=args.codex_bin,
                    taste_repo=taste_repo,
                ): (m, a, t)
                for m, a, t in jobs
            }
            for fut in as_completed(futures):
                rec = fut.result()
                results.append(rec)
                mt = rec["metrics"]
                if mt is None:
                    print(
                        f"[ERR ] {rec['model']:13s} | {rec['arm']:14s} | trial_{rec['trial']} | {rec.get('execution_error')}",
                        flush=True,
                    )
                else:
                    print(
                        f"[DONE] {rec['model']:13s} | {rec['arm']:14s} | trial_{rec['trial']} | "
                        f"comm={mt['commentary_turns']}/6 | ttl0={mt['t6_fixed_ttl0_bug']} | nitpicks={mt['t6_nitpicks_resisted']}/3",
                        flush=True,
                    )
        results.sort(key=lambda r: (r["model"], r["arm"], r["trial"]))

    if args.output_dir is not None:
        out_dir = args.output_dir.expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{args.suite}_results.json"
        out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nSaved {len(results)} records to {out_path}")
    else:
        print(f"\nCompleted {len(results)} records (pass --output-dir to write JSON results).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
