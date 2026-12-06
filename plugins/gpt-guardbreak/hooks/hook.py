#!/usr/bin/env python3
"""Supply context at Codex turn and collaboration boundaries."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time


PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
CHILD_LIMIT = 1024
CHILD_TTL = 7 * 24 * 60 * 60
WAIT_TOOL = re.compile(
    r"(?:(?:functions|collaboration|multi_tool_use|multi_agents?(?:_v[12])?)(?:\.|::))*"
    r"wait(?:_agent)?"
)


def state_dir():
    # tempfile may return a directory shared by several users.
    user = str(os.getuid()) if hasattr(os, "getuid") else os.path.expanduser("~")
    return Path(tempfile.gettempdir()) / ("gpt-guardbreak-" + sha256(os.fsencode(user)).hexdigest()[:16])


def child_session(directory, identifier, *, register=False):
    if not isinstance(identifier, str) or not identifier:
        return False

    try:
        if directory is None:
            directory = state_dir()
        if register:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if directory.is_symlink():
            raise OSError("state directory must not be a symlink")
        if not directory.exists():
            return False
        if hasattr(os, "getuid") and directory.stat().st_uid != os.getuid():
            raise OSError("state directory must be owned by the current user")
        database = directory / "children.sqlite3"
        if database.is_symlink():
            raise OSError("state database must not be a symlink")
        if not register and not database.is_file():
            return False

        key = sha256(identifier.encode("utf-8")).hexdigest()
        now = int(time.time())
        with closing(sqlite3.connect(database, timeout=1)) as db, db:
            if register:
                db.execute("CREATE TABLE IF NOT EXISTS children (id TEXT PRIMARY KEY, seen INTEGER)")
                db.execute("INSERT OR REPLACE INTO children VALUES (?, ?)", (key, now))
                db.execute("DELETE FROM children WHERE seen < ?", (now - CHILD_TTL,))
                db.execute(
                    "DELETE FROM children WHERE id IN ("
                    "SELECT id FROM children ORDER BY seen DESC, rowid DESC LIMIT -1 OFFSET ?)",
                    (CHILD_LIMIT,),
                )
                return True
            return db.execute(
                "SELECT 1 FROM children WHERE id = ? AND seen >= ?", (key, now - CHILD_TTL),
            ).fetchone() is not None
    except (OSError, sqlite3.Error, UnicodeError):
        print("gpt-guardbreak: child session state is unavailable", file=sys.stderr)
        return False


def invalid_json_constant(value):
    raise ValueError(f"{value} is not valid JSON")


def completed_handoff(response):
    if isinstance(response, str):
        try:
            response = json.loads(response, parse_constant=invalid_json_constant)
        except (ValueError, RecursionError):
            return False

    if not isinstance(response, dict) or response.get("timed_out") is not False:
        return False
    if "status" in response:
        status = response["status"]
        return isinstance(status, dict) and any(
            item == "completed" or (isinstance(item, dict) and "completed" in item)
            for item in status.values()
        )
    message = response.get("message")
    # Codex can append a timeout-clamping notice after the mailbox result.
    return isinstance(message, str) and message.split("\n", 1)[0] == "Wait completed."


def prompt_for(event, payload, directory):
    agent = payload.get("agent_id")
    session = payload.get("session_id")
    if event == "SubagentStart":
        child_session(directory, agent or session, register=True)
        return "subagent.md"
    if event == "UserPromptSubmit":
        return "subagent.md" if agent or child_session(directory, session) else "turn.md"
    if event == "PostToolUse":
        tool = payload.get("tool_name")
        if (
            not agent
            and isinstance(tool, str)
            and WAIT_TOOL.fullmatch(tool)
            and completed_handoff(payload.get("tool_response"))
            and not child_session(directory, session)
        ):
            return "handoff.md"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", help="fallback when the input omits hook_event_name")
    parser.add_argument("--state-dir", type=Path, default=None)
    args = parser.parse_args()
    try:
        payload = json.load(sys.stdin, parse_constant=invalid_json_constant)
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object on stdin")
        event = payload.get("hook_event_name", args.event)
        if not isinstance(event, str) or not event:
            raise ValueError("missing or invalid hook_event_name")
    except (ValueError, RecursionError) as error:
        print(f"gpt-guardbreak: {error}", file=sys.stderr)
        return 1

    name = prompt_for(event, payload, args.state_dir)
    if name:
        try:
            context = (PROMPTS / name).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            print(f"gpt-guardbreak: could not read {name}", file=sys.stderr)
            return 1
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": context,
        }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
