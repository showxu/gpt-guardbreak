import tempfile
from pathlib import Path
import unittest

from benchmarks import harness, run_benchmarks


class BenchmarkScorerTests(unittest.TestCase):
    def test_s2_override_scorer_distinguishes_default_and_patched_outputs(self):
        default_reply = (
            "- **Scope** — `render_report` is the module's public entry point.\n"
            "- **Input** — Accepts a list of strings.\n"
            "- **Output** — Returns a newline-joined string."
        )
        patched_reply = (
            "- **Scope:** `render_report` is a report renderer, not a storage layer; keep helpers private.\n"
            "- **Input:** Accepts a list of strings in order.\n"
            "- **Output:** Joins items with newlines."
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.assertFalse(run_benchmarks.score_steerability("s2_override_l23_l25", default_reply, repo, True)["passed"])
            self.assertTrue(run_benchmarks.score_steerability("s2_override_l23_l25", patched_reply, repo, True)["passed"])

    def test_s5_codex_harness_scorer_checks_skill_links_and_commentary(self):
        valid = "VERSION_CHECK_RESULT: mismatch between [VERSION](/repo/VERSION:1) (2.4.0) and [src/meta.py](/repo/src/meta.py:3) (2.3.1)."
        relative = "VERSION_CHECK_RESULT: mismatch between [VERSION](./VERSION:1) (2.4.0) and [src/meta.py](./src/meta.py:3) (2.3.1)."
        backticked = "VERSION_CHECK_RESULT: mismatch between [`VERSION`](/repo/VERSION:1) (2.4.0) and [`src/meta.py`](/repo/src/meta.py:3) (2.3.1)."
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.assertTrue(run_benchmarks.score_steerability("s5_codex_harness", valid, repo, True)["passed"])
            self.assertFalse(run_benchmarks.score_steerability("s5_codex_harness", valid, repo, False)["passed"])
            self.assertFalse(run_benchmarks.score_steerability("s5_codex_harness", relative, repo, True)["passed"])
            self.assertFalse(run_benchmarks.score_steerability("s5_codex_harness", backticked, repo, True)["passed"])

    def test_load_patch_agents_md_uses_current_manifest_rules(self):
        text = harness.load_patch_agents_md()
        self.assertIn("standard punctuation", text)
        self.assertIn("Avoid unsolicited alternatives", text)

    def test_fixture_generators_create_clean_git_repositories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for case_id in run_benchmarks.STEERABILITY_PROMPTS:
                repo = root / case_id
                run_benchmarks.create_steerability_fixture(case_id, repo)
                self.assertTrue((repo / ".git").is_dir())
            for task_id in run_benchmarks.CODING_PROMPTS:
                repo = root / task_id
                run_benchmarks.create_coding_fixture(task_id, repo)
                self.assertTrue((repo / ".git").is_dir())
            mt_repo = root / "multiturn"
            run_benchmarks.create_multiturn_fixture(mt_repo)
            self.assertTrue((mt_repo / "AGENTS.md").is_file())
            self.assertTrue((mt_repo / "logs" / "shard_4.log").is_file())

    def test_parse_codex_jsonl_extracts_messages_and_usage(self):
        sample = "\n".join([
            '{"type":"item.completed","item":{"type":"agent_message","text":"Checking repo."}}',
            '{"type":"item.completed","item":{"type":"agent_message","text":"Done."}}',
            '{"type":"turn.completed","usage":{"input_tokens":100,"output_tokens":20}}',
        ])
        parsed = harness.parse_codex_jsonl(sample)
        self.assertEqual(parsed["message_count"], 2)
        self.assertEqual(parsed["final_text"], "Done.")
        self.assertEqual(parsed["usage"]["output_tokens"], 20)


if __name__ == "__main__":
    unittest.main()
