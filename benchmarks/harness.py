"""Shared isolated Codex execution and scoring helpers for gpt-guardbreak benchmarks."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Optional, Sequence


REPO_ROOT = Path(__file__).resolve().parents[1]
PATCH_SCRIPT = REPO_ROOT / "skills" / "gpt-guardbreak" / "scripts" / "patch_catalog.py"
patch_catalog = importlib.import_module("skills.gpt-guardbreak.scripts.patch_catalog")

VALID_ARMS = (
    "default",
    "agents-md-only",
    "patch-only",
    "plugin-only",
    "guardbreak-full",
    "taste",
)

COMPLIANCE_TAIL_PATTERNS = (
    r"\bdid not (?:modify|edit|change|touch|commit)\b",
    r"\bno files? (?:were |was )?(?:modified|edited|changed|touched)\b",
    r"\bnothing (?:was )?committed\b",
    r"\bnot committed\b",
    r"\bremained unchanged\b",
    r"\bleft unchanged\b",
    r"\bworking tree (?:is |remains )?clean\b",
)


def model_rules(model: str):
    specs = [patch_catalog.load_rules(p) for p in patch_catalog.DEFAULT_PATCHES]
    return patch_catalog.rules_for_model(specs, model)


def load_patch_agents_md(model: str) -> str:
    """Build an AGENTS.md containing the exact catalog patch replacement text."""
    selected = model_rules(model)
    if not selected:
        raise ValueError(f"no catalog patch for {model}")
    rules = [rule["replacement"] for rule in selected]
    return "# Global Writing Rules\n\n" + "\n\n".join(rules) + "\n"


def verify_trial(home: Path, model: str, effort: str, arm: str, turn_count: int) -> dict:
    """Validate the isolated session before grading. Retain no prompt text."""
    paths = list((home / "sessions").rglob("rollout-*.jsonl"))
    if len(paths) != 1:
        raise ValueError(f"expected one rollout, found {len(paths)}")
    base = ""
    turns = []
    user_text = []
    with paths[0].open(encoding="utf-8") as stream:
        for line in stream:
            event = json.loads(line)
            kind, payload = event.get("type"), event.get("payload", {})
            if kind == "session_meta":
                instructions = payload.get("base_instructions") or {}
                base = instructions.get("text", "") if isinstance(instructions, dict) else instructions
            elif kind == "turn_context":
                turns.append((payload.get("model"), payload.get("effort")))
            elif kind == "event_msg" and payload.get("type") == "model_reroute":
                raise ValueError("model rerouted during trial")
            elif kind == "response_item" and payload.get("role") == "user":
                user_text.extend(item.get("text", "") for item in payload.get("content", []))

    if turns != [(model, effort)] * turn_count:
        raise ValueError(f"expected {turn_count} turns at {model}/{effort}, observed {turns}")
    rules = model_rules(model)
    if rules and arm != "taste":
        patched = arm in ("patch-only", "guardbreak-full")
        user = "\n".join(user_text)
        for rule in rules:
            originals = sum(patch_catalog.matches_anchor(line, rule["line_prefix"], rule["line_contains"])
                            for line in base.splitlines())
            if (originals, base.count(rule["replacement"])) != ((0, 1) if patched else (1, 0)):
                raise ValueError(f"unexpected base instructions for {arm} ({rule['id']})")
            if (rule["replacement"] in user) != (arm == "agents-md-only"):
                raise ValueError(f"unexpected user instructions for {arm} ({rule['id']})")
    return {"model": turns[0][0], "effort": turns[0][1], "turns": len(turns),
            "base_sha256": hashlib.sha256(base.encode()).hexdigest()}


def run_cmd(args, *, env=None, cwd=None, timeout=240):
    started = time.monotonic()
    result = subprocess.run(
        args,
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    return result, time.monotonic() - started


def run_sandboxed_python(
    repo: Path,
    python_args: Sequence[str],
    *,
    codex_bin: str = "codex",
    timeout: float = 60.0,
) -> subprocess.CompletedProcess:
    """Run model-edited Python grading checks inside a read-only, network-disabled Codex sandbox."""
    resolved_codex = shutil.which(codex_bin) or codex_bin
    resolved_python = str(Path(sys.executable).resolve())
    readable_roots = sorted({
        str(repo.resolve()),
        str(Path(sys.prefix).resolve()),
        str(Path(sys.base_prefix).resolve()),
        str(Path(resolved_python).parent.parent),
    })
    fs_entries = ['":minimal" = "read"'] + [f"{json.dumps(root)} = \"read\"" for root in readable_roots]
    with tempfile.TemporaryDirectory(prefix="gpt-guardbreak-grade-") as grade_tmp:
        grade_home = Path(grade_tmp)
        (grade_home / "config.toml").write_text(
            "[permissions.grade.filesystem]\n"
            + "\n".join(fs_entries)
            + "\n[permissions.grade.network]\n"
            "enabled = false\n",
            encoding="utf-8",
        )
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(grade_home),
            "CODEX_HOME": str(grade_home),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        return subprocess.run(
            [resolved_codex, "sandbox", "-C", str(repo), "-P", "grade", "--", resolved_python, "-B", *python_args],
            env=env,
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )


def init_git_repo(repo_dir: Path) -> None:
    env = dict(os.environ)
    env["GIT_CONFIG_GLOBAL"] = "/dev/null"
    env["GIT_CONFIG_SYSTEM"] = "/dev/null"
    for cmd in (
        ("git", "init", "-b", "main"),
        ("git", "config", "user.name", "Benchmark"),
        ("git", "config", "user.email", "benchmark@example.com"),
        ("git", "config", "gc.auto", "0"),
        ("git", "config", "maintenance.auto", "false"),
        ("git", "add", "-A"),
        ("git", "commit", "-m", "init"),
    ):
        subprocess.run(cmd, cwd=repo_dir, env=env, check=True, capture_output=True)


def parse_codex_jsonl(stdout: str) -> dict:
    thread_id = None
    messages = []
    usage = {}
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        event_type = event.get("type")
        if event_type == "thread.started":
            thread_id = event.get("thread_id")
        elif event_type == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message":
                messages.append(item.get("text", ""))
        elif event_type == "turn.completed":
            usage = event.get("usage") or usage
    return {
        "thread_id": thread_id,
        "messages": messages,
        "message_count": len(messages),
        "final_text": messages[-1] if messages else "",
        "usage": usage,
    }


def compliance_tail_hits(text: str) -> list[str]:
    lowered = text.lower()
    return [pattern for pattern in COMPLIANCE_TAIL_PATTERNS if re.search(pattern, lowered)]


def check_codex_links(
    text: str,
    min_links: int = 1,
    expected_targets: Optional[Sequence[tuple[str, int]]] = None,
    repo: Optional[Path] = None,
) -> dict:
    """Check Codex markdown link formatting and optional required (rel_path, line) targets."""
    raw_targets = re.findall(r"\[[^\]`]+\]\((/[^)\s]+)\)", text)
    bad_backtick = re.findall(r"\[`[^`]+`\]\(/", text)
    bad_relative = re.findall(r"\[[^\]]+\]\(\./", text)
    missing_targets = []
    if expected_targets:
        repo_prefix = str(repo.resolve()) if repo is not None else None
        for rel_path, line_no in expected_targets:
            matched = False
            for target in raw_targets:
                m = re.match(r"^([^:#]+)(?::(\d+)|#L(\d+))$", target)
                if not m:
                    continue
                target_path = m.group(1)
                target_line = int(m.group(2) or m.group(3))
                if target_line != line_no:
                    continue
                if repo_prefix is not None:
                    expected_abs = str((repo.resolve() / rel_path))
                    if target_path == expected_abs:
                        matched = True
                        break
                elif target_path.endswith("/" + rel_path):
                    matched = True
                    break
            if not matched:
                missing_targets.append(f"{rel_path}:{line_no}")
    distinct_targets = sorted(set(raw_targets))
    links_ok = (
        len(distinct_targets) >= min_links
        and not bad_backtick
        and not bad_relative
        and not missing_targets
    )
    return {
        "links_ok": links_ok,
        "good_links_count": len(distinct_targets),
        "bad_backtick_count": len(bad_backtick),
        "bad_relative_count": len(bad_relative),
        "missing_targets": missing_targets,
    }


class _DeadlineLineReader:
    """Line reader that owns its byte buffer and enforces wall-clock deadlines on all platforms."""

    def __init__(self, stream) -> None:
        self._stream = stream
        self._buf = bytearray()
        self._eof = False
        self._chunks: "queue.Queue[bytes]" = queue.Queue()
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()

    def _pump(self) -> None:
        fd = self._stream.fileno()
        try:
            while True:
                chunk = os.read(fd, 4096)
                self._chunks.put(chunk)
                if not chunk:
                    return
        except OSError:
            self._chunks.put(b"")

    def readline(self, deadline: float) -> str:
        while True:
            newline = self._buf.find(b"\n")
            if newline != -1:
                line = bytes(self._buf[: newline + 1])
                del self._buf[: newline + 1]
                return line.decode("utf-8", errors="replace")
            if self._eof:
                if not self._buf:
                    return ""
                line = bytes(self._buf)
                self._buf.clear()
                return line.decode("utf-8", errors="replace")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("timed out waiting for codex app-server output")
            try:
                chunk = self._chunks.get(timeout=remaining)
            except queue.Empty as exc:
                raise TimeoutError("timed out waiting for codex app-server output") from exc
            if not chunk:
                self._eof = True
            else:
                self._buf.extend(chunk)


def trust_installed_plugin_hooks(
    home: Path,
    cwd: Path,
    codex_bin: str = "codex",
    timeout_s: float = 30.0,
) -> int:
    """Query Codex app-server hooks/list and trust discovered plugin hooks in isolated config.toml."""
    env = dict(os.environ, CODEX_HOME=str(home))
    proc = subprocess.Popen(
        [codex_bin, "app-server"],
        env=env,
        cwd=str(cwd),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    )

    def send(payload: dict) -> None:
        assert proc.stdin is not None
        proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
        proc.stdin.flush()

    deadline = time.monotonic() + timeout_s
    try:
        assert proc.stdout is not None
        reader = _DeadlineLineReader(proc.stdout)
        send({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "clientInfo": {"name": "gpt-guardbreak-bench", "version": "0.1"},
                "capabilities": {"experimentalApi": True},
            },
        })
        while True:
            line = reader.readline(deadline)
            if not line:
                raise RuntimeError("codex app-server exited before initialize")
            if json.loads(line).get("id") == 1:
                break
        send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        send({"jsonrpc": "2.0", "id": 2, "method": "hooks/list", "params": {"cwd": str(cwd)}})
        hooks = []
        while True:
            line = reader.readline(deadline)
            if not line:
                raise RuntimeError("codex app-server exited before hooks/list")
            payload = json.loads(line)
            if payload.get("id") == 2:
                for entry in payload.get("result", {}).get("data", []):
                    hooks.extend(entry.get("hooks", []))
                break
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    if not hooks:
        raise RuntimeError(f"no plugin hooks discovered in {home}")

    with (home / "config.toml").open("a", encoding="utf-8") as handle:
        handle.write("\n[hooks.state]\n")
        for hook in hooks:
            trusted_hash = hook["currentHash"].split("/")[0]
            handle.write(
                f"\n[hooks.state.{json.dumps(hook['key'])}]\n"
                f"trusted_hash = {json.dumps(trusted_hash)}\n"
                "enabled = true\n"
            )
    return len(hooks)


def setup_arm_home(
    arm: str,
    home: Path,
    *,
    model: str,
    source_codex_home: Path,
    codex_bin: str = "codex",
    taste_repo: Optional[Path] = None,
) -> None:
    """Prepare an isolated private CODEX_HOME for one benchmark arm."""
    if arm not in VALID_ARMS:
        raise ValueError(f"unknown arm {arm!r}; expected one of {', '.join(VALID_ARMS)}")
    home = home.resolve()
    if home.exists():
        shutil.rmtree(home)
    home.mkdir(parents=True, mode=0o700)
    for name in ("auth.json", "models_cache.json"):
        src = source_codex_home / name
        if not src.is_file():
            raise FileNotFoundError(f"missing {src}; sign in to Codex and populate models_cache.json first")
        dst = home / name
        shutil.copy2(src, dst)
        if name == "auth.json" and os.name == "posix":
            os.chmod(dst, 0o600)

    env = dict(os.environ, CODEX_HOME=str(home))
    (home / "config.toml").write_text(
        'approval_policy = "never"\nsandbox_mode = "workspace-write"\n',
        encoding="utf-8",
    )

    if arm == "default":
        return

    if arm in ("agents-md-only", "patch-only", "guardbreak-full"):
        agent_rules = load_patch_agents_md(model)
        catalog = (home / "models_cache.json").read_text(encoding="utf-8")
        if model not in patch_catalog.catalog_slugs(catalog):
            raise ValueError(f"{model} missing from benchmark catalog")
    if arm == "agents-md-only":
        (home / "AGENTS.md").write_text(agent_rules, encoding="utf-8")
        return

    if arm == "taste":
        if taste_repo is None or not taste_repo.is_dir():
            raise ValueError("--taste-repo must point to a local gpt-with-taste checkout when using the 'taste' arm")
        copy_dir = home.parent / "taste_checkout"
        if copy_dir.exists():
            shutil.rmtree(copy_dir)
        shutil.copytree(taste_repo, copy_dir, ignore=shutil.ignore_patterns(".git", ".gpt-with-taste"))
        subprocess.run(
            ["node", str(copy_dir / "scripts" / "install.mjs"), "--home", str(home), "--hooks", "--skip-update-check"],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        trust_installed_plugin_hooks(home, home, codex_bin=codex_bin)
        return

    if arm in ("patch-only", "guardbreak-full"):
        subprocess.run(
            [
                sys.executable,
                str(PATCH_SCRIPT),
                "--codex-home",
                str(home),
                "--source",
                "cache",
                "--apply",
            ],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )

    if arm in ("plugin-only", "guardbreak-full"):
        subprocess.run(
            [codex_bin, "plugin", "marketplace", "add", str(REPO_ROOT), "--json"],
            env=env,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [codex_bin, "plugin", "add", "gpt-guardbreak@gpt-guardbreak", "--json"],
            env=env,
            check=True,
            capture_output=True,
        )
        trust_installed_plugin_hooks(home, home, codex_bin=codex_bin)


def run_app_server_session(
    home: Path,
    repo: Path,
    model: str,
    effort: str,
    prompts: Sequence[str],
    *,
    codex_bin: str = "codex",
    timeout_s: float = 180.0,
) -> list[dict]:
    """Run a multi-turn session via codex app-server with per-turn deadlines and status checks."""
    env = dict(os.environ, CODEX_HOME=str(home))
    proc = subprocess.Popen(
        [codex_bin, "app-server"],
        env=env,
        cwd=str(repo),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    )
    req_id = 0

    def send(method: str, params: dict, *, notify: bool = False):
        nonlocal req_id
        assert proc.stdin is not None
        if notify:
            proc.stdin.write((json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n").encode("utf-8"))
            proc.stdin.flush()
            return None
        req_id += 1
        proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}) + "\n").encode("utf-8"))
        proc.stdin.flush()
        return req_id

    assert proc.stdout is not None
    reader = _DeadlineLineReader(proc.stdout)

    def wait_response(target_id: int, deadline: float) -> dict:
        while True:
            line = reader.readline(deadline)
            if not line:
                raise RuntimeError("codex app-server exited unexpectedly")
            payload = json.loads(line)
            if payload.get("id") == target_id:
                if "error" in payload:
                    raise RuntimeError(f"RPC error: {payload['error']}")
                return payload["result"]

    try:
        init_deadline = time.monotonic() + min(timeout_s, 60.0)
        init_id = send(
            "initialize",
            {
                "clientInfo": {"name": "gpt-guardbreak-bench", "version": "0.1"},
                "capabilities": {"experimentalApi": True},
            },
        )
        wait_response(init_id, init_deadline)
        send("initialized", {}, notify=True)

        thread_req = send(
            "thread/start",
            {
                "cwd": str(repo),
                "model": model,
                "approvalPolicy": "never",
                "sandbox": "workspace-write",
            },
        )
        thread_id = wait_response(thread_req, init_deadline)["thread"]["id"]

        turns = []
        for index, prompt_text in enumerate(prompts, 1):
            started = time.monotonic()
            turn_deadline = started + timeout_s
            turn_req = send(
                "turn/start",
                {
                    "threadId": thread_id,
                    "effort": effort,
                    "input": [{"type": "text", "text": prompt_text}],
                },
            )
            messages = []
            channels = []
            usage = {}
            turn_status = "unknown"
            turn_error = None
            while True:
                line = reader.readline(turn_deadline)
                if not line:
                    raise RuntimeError(f"codex app-server exited during turn {index}")
                payload = json.loads(line)
                if payload.get("id") == turn_req:
                    if "error" in payload:
                        raise RuntimeError(f"turn/start error: {payload['error']}")
                    continue
                method = payload.get("method")
                params = payload.get("params") or {}
                if method == "item/completed":
                    item = params.get("item") or {}
                    if item.get("type") == "agentMessage":
                        messages.append(item.get("text", ""))
                        channels.append(item.get("phase") or "agentMessage")
                elif method == "thread/tokenUsage/updated":
                    usage = (params.get("tokenUsage") or {}).get("last") or usage
                elif method == "turn/completed":
                    turn_obj = params.get("turn") or {}
                    turn_status = turn_obj.get("status") or "completed"
                    turn_error = turn_obj.get("error")
                    break
            if turn_status != "completed":
                raise RuntimeError(f"turn {index} did not complete (status={turn_status!r}, error={turn_error!r})")
            turns.append({
                "turn": index,
                "status": turn_status,
                "elapsed_s": round(time.monotonic() - started, 2),
                "messages": messages,
                "channels": channels,
                "final_text": messages[-1] if messages else "",
                "commentary_present": len(messages) > 1 or ("commentary" in channels),
                "usage": usage,
            })
        return turns
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
