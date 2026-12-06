from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "gpt-guardbreak"
SCRIPT = PLUGIN / "hooks" / "hook.py"


class HookTests(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.state = state.name

    def run_hook(self, event=None, *, raw=None, fallback=None, state_dir=None, **fields):
        if event is not None:
            fields["hook_event_name"] = event
        args = [sys.executable, str(SCRIPT), "--state-dir", str(state_dir or self.state)]
        if fallback:
            args.extend(["--event", fallback])
        return subprocess.run(
            args, input=json.dumps(fields) if raw is None else raw,
            text=True, capture_output=True, check=False,
        )

    def assert_prompt(self, result, event, file, *, stderr=""):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, stderr)
        self.assertEqual(json.loads(result.stdout), {"hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": (PLUGIN / "prompts" / file).read_text().strip(),
        }})

    def test_submit_routes_by_agent_and_uses_actual_event(self):
        self.assert_prompt(self.run_hook(
            "UserPromptSubmit", session_id="main", fallback="PostToolUse",
        ), "UserPromptSubmit", "turn.md")
        self.assert_prompt(self.run_hook(
            fallback="UserPromptSubmit", agent_id="child",
        ), "UserPromptSubmit", "subagent.md")

    def test_subagent_registration_identifies_child_without_marking_parent(self):
        self.assert_prompt(self.run_hook(
            "SubagentStart", session_id="parent", agent_id="child",
        ), "SubagentStart", "subagent.md")
        for session, prompt in (("parent", "turn.md"), ("child", "subagent.md")):
            with self.subTest(session=session):
                self.assert_prompt(self.run_hook(
                    "UserPromptSubmit", session_id=session,
                ), "UserPromptSubmit", prompt)

    def test_subagent_registration_falls_back_to_session_id(self):
        self.assert_prompt(self.run_hook(
            "SubagentStart", session_id="child",
        ), "SubagentStart", "subagent.md")
        self.assert_prompt(self.run_hook(
            "UserPromptSubmit", session_id="child",
        ), "UserPromptSubmit", "subagent.md")

    @unittest.skipIf(os.name == "nt", "symlinks may require additional privileges on Windows")
    def test_child_state_rejects_directory_and_database_symlinks(self):
        self.assert_prompt(self.run_hook(
            "SubagentStart", agent_id="child",
        ), "SubagentStart", "subagent.md")
        state = Path(self.state)
        linked_directory = state / "linked-directory"
        linked_directory.symlink_to(state, target_is_directory=True)
        linked_database_dir = state / "linked-database"
        linked_database_dir.mkdir()
        (linked_database_dir / "children.sqlite3").symlink_to(state / "children.sqlite3")
        unavailable = "gpt-guardbreak: child session state is unavailable\n"
        for directory in (linked_directory, linked_database_dir):
            with self.subTest(directory=directory.name):
                result = self.run_hook("UserPromptSubmit", session_id="child", state_dir=directory)
                self.assert_prompt(result, "UserPromptSubmit", "turn.md", stderr=unavailable)

                result = self.run_hook("SubagentStart", agent_id="new-child", state_dir=directory)
                self.assert_prompt(result, "SubagentStart", "subagent.md", stderr=unavailable)
                self.assert_prompt(self.run_hook(
                    "UserPromptSubmit", session_id="new-child",
                ), "UserPromptSubmit", "turn.md")

    def test_expired_state_is_ignored_and_pruned_on_registration(self):
        self.run_hook("SubagentStart", agent_id="expired")
        database = Path(self.state) / "children.sqlite3"
        with closing(sqlite3.connect(database)) as state, state:
            state.execute("UPDATE children SET seen = 0")
        self.assert_prompt(self.run_hook(
            "UserPromptSubmit", session_id="expired",
        ), "UserPromptSubmit", "turn.md")
        self.run_hook("SubagentStart", agent_id="current")
        with closing(sqlite3.connect(database)) as state:
            self.assertEqual(state.execute("SELECT COUNT(*) FROM children").fetchone()[0], 1)

    def test_post_tool_use_with_completed_receipt(self):
        receipt = {"timed_out": False, "status": {"child": {"completed": "done"}}}
        for tool in ("wait_agent", "wait", "functions.wait_agent", "multi_tool_use.wait_agent"):
            with self.subTest(tool=tool):
                self.assert_prompt(self.run_hook(
                    "PostToolUse", tool_name=tool, tool_response=receipt,
                ), "PostToolUse", "handoff.md")

    def test_post_tool_use_with_mailbox_wakeup(self):
        for message in (
            "Wait completed.",
            "Wait completed.\n\n Requested timeout of 1ms was clamped to the minimum of 100ms.",
        ):
            with self.subTest(message=message):
                self.assert_prompt(self.run_hook(
                    "PostToolUse", tool_name="wait",
                    tool_response={"timed_out": False, "message": message},
                ), "PostToolUse", "handoff.md")

    def test_post_tool_use_accepts_stringified_response(self):
        self.assert_prompt(self.run_hook(
            "PostToolUse", tool_name="wait_agent", tool_response=json.dumps({
                "timed_out": False, "status": {"child": {"completed": None}},
            }),
        ), "PostToolUse", "handoff.md")

    def test_post_tool_use_skips_non_handoffs_and_children(self):
        completed = {"timed_out": False, "message": "Wait completed."}
        self.run_hook("SubagentStart", agent_id="child")
        cases = (
            {"tool_response": {"timed_out": True, "status": {"child": {"completed": "done"}}}},
            {"tool_response": {"timed_out": False, "status": {"child": "running"}}},
            {"tool_response": {"timed_out": False, "message": "Wait interrupted by new input."}},
            {"tool_response": dict(completed, status={})},
            {"tool_response": {"message": "Wait completed."}},
            {"tool_response": "invalid response"},
            {"tool_name": "read_file"},
            {"tool_name": "unrelated.wait"},
            {"agent_id": "unregistered"},
            {"session_id": "child"},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                result = self.run_hook("PostToolUse", **dict(
                    {"tool_name": "wait_agent", "tool_response": completed}, **overrides,
                ))
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_invalid_stdin_and_missing_event_report_wiring_error(self):
        for invalid in ("{", "", "[]", '{"hook_event_name": 1}', "{}", '{"value": NaN}'):
            with self.subTest(invalid=invalid):
                result = self.run_hook(raw=invalid)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertIn("gpt-guardbreak:", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_unknown_event_is_a_no_op(self):
        result = self.run_hook("SessionEnd")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_no_op_and_malformed_json_when_temp_directory_is_unavailable(self):
        env = dict(os.environ, TMPDIR=str(Path(self.state) / "missing"))
        # Restrict tempfile to TMPDIR so system fallbacks cannot mask the failure.
        code = (
            "import os, runpy, sys\n"
            "from unittest.mock import patch\n"
            "with patch('tempfile._candidate_tempdir_list', return_value=[os.environ['TMPDIR']]):\n"
            "    runpy.run_path(sys.argv.pop(1), run_name='__main__')\n"
        )
        for raw, returncode in (('{"hook_event_name": "SessionEnd"}', 0), ("{", 1)):
            with self.subTest(raw=raw):
                result = subprocess.run(
                    [sys.executable, "-c", code, str(SCRIPT)], input=raw, env=env,
                    text=True, capture_output=True, check=False,
                )
                self.assertEqual(result.returncode, returncode, result.stderr)
                self.assertEqual(result.stdout, "")
                if returncode:
                    self.assertIn("gpt-guardbreak:", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                else:
                    self.assertEqual(result.stderr, "")


class ManifestTests(unittest.TestCase):
    def test_marketplace_plugin_and_hook_paths(self):
        def read(path):
            return json.loads(path.read_text(encoding="utf-8"))

        market = read(ROOT / ".agents" / "plugins" / "marketplace.json")
        self.assertEqual(market["name"], "gpt-guardbreak")
        self.assertEqual(market["interface"]["displayName"], "GPT Guardbreak")
        self.assertEqual(len(market["plugins"]), 1)
        entry = market["plugins"][0]
        self.assertEqual(entry["source"]["source"], "local")
        self.assertEqual((ROOT / entry["source"]["path"]).resolve(), PLUGIN)
        self.assertEqual(entry["policy"], {"installation": "AVAILABLE", "authentication": "ON_USE"})
        self.assertEqual(entry["category"], "Developer Tools")
        plugin = read(PLUGIN / ".codex-plugin" / "plugin.json")
        self.assertEqual(plugin["name"], entry["name"])
        self.assertEqual(plugin["version"], "0.1.0")
        self.assertEqual(plugin["license"], "MIT")
        hooks = read(PLUGIN / plugin["hooks"])["hooks"]
        self.assertEqual(set(hooks), {"UserPromptSubmit", "SubagentStart", "PostToolUse"})
        for event, groups in hooks.items():
            with self.subTest(event=event):
                self.assertEqual(len(groups), 1)
                group = groups[0]
                self.assertEqual(group.get("matcher"), "wait_agent|wait" if event == "PostToolUse" else None)
                self.assertEqual(group["hooks"], [{
                    "type": "command",
                    "command": 'python3 "${PLUGIN_ROOT}/hooks/hook.py" --event ' + event,
                }])
        self.assertTrue(os.access(SCRIPT, os.X_OK))
