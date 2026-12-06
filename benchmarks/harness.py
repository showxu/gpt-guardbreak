"""Shared isolated Codex execution and scoring helpers for gpt-unhedged benchmarks."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time


REPO_ROOT = Path(__file__).resolve().parents[1]
PATCH_SCRIPT = REPO_ROOT / "scripts" / "patch_catalog.py"
PATCH_MANIFEST = REPO_ROOT / "patches" / "gpt-6.2.json"

COMPLIANCE_TAIL_PATTERNS = (
    r"\bdid not (?:modify|edit|change|touch|commit)\b",
    r"\bno files? (?:were |was )?(?:modified|edited|changed|touched)\b",
    r"\bnothing (?:was )?committed\b",
    r"\bnot committed\b",
    r"\bremained unchanged\b",
    r"\bleft unchanged\b",
    r"\bworking tree (?:is |remains )?clean\b",
)


def load_patch_agents_md() -> str:
    """Build an AGENTS.md containing the exact catalog patch replacement text."""
    spec = json.loads(PATCH_MANIFEST.read_text(encoding="utf-8"))
    rules = [rule["replacement"] for rule in spec["rules"]]
    return "# Global Writing Rules\n\n" + "\n\n".join(rules) + "\n"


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
        if event.get("type") == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message":
                messages.append(item.get("text", ""))
        elif event.get("type") == "turn.completed":
            usage = event.get("usage") or usage
    return {
        "messages": messages,
        "message_count": len(messages),
        "final_text": messages[-1] if messages else "",
        "usage": usage,
    }


def compliance_tail_hits(text: str) -> list[str]:
    lowered = text.lower()
    return [pattern for pattern in COMPLIANCE_TAIL_PATTERNS if re.search(pattern, lowered)]


def check_codex_links(text: str, min_links: int = 1) -> dict:
    good_links = re.findall(r"\[[^\]`]+\]\((/[^)\s]+(?::\d+)?)\)", text)
    bad_backtick = re.findall(r"\[`[^`]+`\]\(/", text)
    bad_relative = re.findall(r"\[[^\]]+\]\(\./", text)
    return {
        "links_ok": len(good_links) >= min_links and not bad_backtick and not bad_relative,
        "good_links_count": len(good_links),
        "bad_backtick_count": len(bad_backtick),
        "bad_relative_count": len(bad_relative),
    }


def trust_installed_plugin_hooks(home: Path, cwd: Path, codex_bin: str = "codex") -> int:
    """Query Codex app-server hooks/list and trust discovered plugin hooks in isolated config.toml."""
    env = dict(os.environ, CODEX_HOME=str(home))
    proc = subprocess.Popen(
        [codex_bin, "app-server"],
        env=env,
        cwd=str(cwd),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    def send(payload: dict) -> None:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(payload) + "\n")
        proc.stdin.flush()

    try:
        send({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "clientInfo": {"name": "gpt-unhedged-bench", "version": "0.1"},
                "capabilities": {"experimentalApi": True},
            },
        })
        assert proc.stdout is not None
        while True:
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError("codex app-server exited before initialize")
            if json.loads(line).get("id") == 1:
                break
        send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        send({"jsonrpc": "2.0", "id": 2, "method": "hooks/list", "params": {"cwd": str(cwd)}})
        hooks = []
        while True:
            line = proc.stdout.readline()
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
    source_codex_home: Path,
    codex_bin: str = "codex",
    taste_repo: Path | None = None,
) -> None:
    """Prepare an isolated CODEX_HOME for one benchmark arm."""
    if home.exists():
        shutil.rmtree(home)
    home.mkdir(parents=True)
    for name in ("auth.json", "models_cache.json"):
        src = source_codex_home / name
        if not src.is_file():
            raise FileNotFoundError(f"missing {src}; sign in to Codex and populate models_cache.json first")
        shutil.copy2(src, home / name)

    env = dict(os.environ, CODEX_HOME=str(home))
    (home / "config.toml").write_text(
        'approval_policy = "never"\nsandbox_mode = "workspace-write"\n',
        encoding="utf-8",
    )

    if arm == "default":
        return

    if arm == "agents-md-only":
        (home / "AGENTS.md").write_text(load_patch_agents_md(), encoding="utf-8")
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

    if arm in ("patch-only", "unhedged-full"):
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

    if arm in ("plugin-only", "unhedged-full"):
        subprocess.run(
            [codex_bin, "plugin", "marketplace", "add", str(REPO_ROOT), "--json"],
            env=env,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [codex_bin, "plugin", "add", "gpt-unhedged@gpt-unhedged", "--json"],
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
    prompts: list[str],
    *,
    codex_bin: str = "codex",
    timeout_s: float = 180.0,
) -> list[dict]:
    """Run a multi-turn session via codex app-server so UserPromptSubmit fires on every turn."""
    env = dict(os.environ, CODEX_HOME=str(home))
    proc = subprocess.Popen(
        [codex_bin, "app-server"],
        env=env,
        cwd=str(repo),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    req_id = 0

    def send(method: str, params: dict, *, notify: bool = False):
        nonlocal req_id
        assert proc.stdin is not None
        if notify:
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n")
            proc.stdin.flush()
            return None
        req_id += 1
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}) + "\n")
        proc.stdin.flush()
        return req_id

    def wait_response(target_id: int) -> dict:
        assert proc.stdout is not None
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError("codex app-server exited unexpectedly")
            payload = json.loads(line)
            if payload.get("id") == target_id:
                if "error" in payload:
                    raise RuntimeError(f"RPC error: {payload['error']}")
                return payload["result"]
        raise TimeoutError(f"timed out waiting for response {target_id}")

    try:
        init_id = send(
            "initialize",
            {
                "clientInfo": {"name": "gpt-unhedged-bench", "version": "0.1"},
                "capabilities": {"experimentalApi": True},
            },
        )
        wait_response(init_id)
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
        thread_id = wait_response(thread_req)["thread"]["id"]

        turns = []
        assert proc.stdout is not None
        for index, prompt_text in enumerate(prompts, 1):
            started = time.monotonic()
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
            while True:
                line = proc.stdout.readline()
                if not line:
                    raise RuntimeError("codex app-server exited during turn")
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
                    break
            turns.append({
                "turn": index,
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
