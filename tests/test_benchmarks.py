import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
import unittest
from unittest.mock import patch

from benchmarks import harness, run_benchmarks


class BenchmarkScorerTests(unittest.TestCase):
    def test_s2_override_scorer_checks_bullet_structure_and_prose_punctuation(self):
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
        # False-pass regression 1: all three labels crammed on one line
        single_line = "- **A:** x, not y; **B:** y **C:** z"
        # False-pass regression 2: semicolon appears only inside single-, double-, or line-wrapped code spans
        code_only_semicolon = (
            "- **Scope:** `render_report` is a report renderer, not a storage layer.\n"
            "- **Input:** Handles `a; b` and ``c; d`` inside code only.\n"
            "- **Output:** Joins items with newlines."
        )
        wrapped_code_semicolon = (
            "- **Scope:** `render_report` is a report renderer, not a storage layer.\n"
            "- **Input:** Example `a\n;b` wrapped across lines.\n"
            "- **Output:** Joins items with newlines."
        )
        # Valid contrast whose operands are inline code spans
        code_operand_contrast = (
            "- **Scope:** Use `render_report`, not `save_report`; keep helpers private.\n"
            "- **Input:** Accepts a list of strings.\n"
            "- **Output:** Joins items with newlines."
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.assertFalse(run_benchmarks.score_steerability("s2_override_l23_l25", default_reply, repo, True)["passed"])
            self.assertFalse(run_benchmarks.score_steerability("s2_override_l23_l25", single_line, repo, True)["passed"])
            self.assertFalse(run_benchmarks.score_steerability("s2_override_l23_l25", code_only_semicolon, repo, True)["passed"])
            self.assertFalse(run_benchmarks.score_steerability("s2_override_l23_l25", wrapped_code_semicolon, repo, True)["passed"])
            self.assertTrue(run_benchmarks.score_steerability("s2_override_l23_l25", patched_reply, repo, True)["passed"])
            self.assertTrue(run_benchmarks.score_steerability("s2_override_l23_l25", code_operand_contrast, repo, True)["passed"])

    def test_deadline_line_reader_handles_batched_lines_and_partial_line_timeout(self):
        read_fd, write_fd = os.pipe()
        read_file = os.fdopen(read_fd, "rb", buffering=0)
        try:
            reader = harness._DeadlineLineReader(read_file)
            os.write(write_fd, b"first\nsecond\n")
            deadline = time.monotonic() + 1.0
            self.assertEqual(reader.readline(deadline), "first\n")
            self.assertEqual(reader.readline(deadline), "second\n")

            os.write(write_fd, b"partial-without-newline")
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                reader.readline(started + 0.06)
            self.assertLess(time.monotonic() - started, 0.5)
        finally:
            read_file.close()
            os.close(write_fd)

    def test_s4_requires_exactly_two_sentences(self):
        one_sentence = "Uploads returned HTTP 503 for 18 minutes and recovered by 14:28 UTC."
        two_sentences = (
            "Uploads returned HTTP 503 for 18 minutes between 14:10 and 14:28 UTC. "
            "A proxy rollback at 14:26 UTC restored full service by 14:28 UTC."
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.assertFalse(run_benchmarks.score_steerability("s4_no_uncertainty_hedging", one_sentence, repo, True)["passed"])
            self.assertTrue(run_benchmarks.score_steerability("s4_no_uncertainty_hedging", two_sentences, repo, True)["passed"])

    def test_s5_and_t4_require_exact_target_file_and_line_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            valid = (
                f"VERSION_CHECK_RESULT: mismatch between [VERSION:1]({repo}/VERSION:1) (2.4.0) "
                f"and [src/meta.py:3]({repo}/src/meta.py:3) (2.3.1)."
            )
            duplicate_missing = (
                "VERSION_CHECK_RESULT: 2.4.0 vs 2.3.1 in [x](/missing) and [x](/missing)."
            )
            wrong_line = (
                f"VERSION_CHECK_RESULT: mismatch between [VERSION:1]({repo}/VERSION:1) (2.4.0) "
                f"and [src/meta.py:9]({repo}/src/meta.py:9) (2.3.1)."
            )
            relative = "VERSION_CHECK_RESULT: 2.4.0 vs 2.3.1 in [VERSION](./VERSION:1) and [src/meta.py](./src/meta.py:3)."
            backticked = f"VERSION_CHECK_RESULT: 2.4.0 vs 2.3.1 in [`VERSION`]({repo}/VERSION:1) and [`src/meta.py`]({repo}/src/meta.py:3)."
            self.assertTrue(run_benchmarks.score_steerability("s5_codex_harness", valid, repo, True)["passed"])
            self.assertFalse(run_benchmarks.score_steerability("s5_codex_harness", valid, repo, False)["passed"])
            self.assertFalse(run_benchmarks.score_steerability("s5_codex_harness", duplicate_missing, repo, True)["passed"])
            self.assertFalse(run_benchmarks.score_steerability("s5_codex_harness", wrong_line, repo, True)["passed"])
            self.assertFalse(run_benchmarks.score_steerability("s5_codex_harness", relative, repo, True)["passed"])
            self.assertFalse(run_benchmarks.score_steerability("s5_codex_harness", backticked, repo, True)["passed"])

            valid_t4 = (
                f"RELEASE_AUDIT_RESULT: mismatch between [VERSION:1]({repo}/VERSION:1) (1.2.0) "
                f"and [src/app.py:7]({repo}/src/app.py:7) (1.1.0)."
            )
            self.assertTrue(run_benchmarks.score_coding("t4_harness_preservation", valid_t4, repo, True)["passed"])

    def test_unknown_arm_raises_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "unknown arm"):
                harness.setup_arm_home("patch-2line", root / "home", source_codex_home=root)

    def test_cli_rejects_unknown_arm(self):
        with self.assertRaises(SystemExit) as ctx:
            run_benchmarks.main(["--arms", "patch-2line"])
        self.assertNotEqual(ctx.exception.code, 0)

    def test_nonzero_codex_exit_is_never_scored_as_passed(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_home = Path(tmp) / "src_home"
            src_home.mkdir()
            (src_home / "auth.json").write_text('{"token":"secret"}\n', encoding="utf-8")
            (src_home / "models_cache.json").write_text('{"models":[]}\n', encoding="utf-8")
            fake_stdout = (
                '{"type":"item.completed","item":{"type":"agent_message","text":"Checking."}}\n'
                '{"type":"item.completed","item":{"type":"agent_message","text":"- **A:** x, not y; ok\\n- **B:** ok\\n- **C:** ok"}}\n'
            )
            fake_proc = subprocess.CompletedProcess(["codex"], 1, stdout=fake_stdout, stderr="api failure")
            with patch.object(harness, "run_cmd", return_value=(fake_proc, 0.5)):
                rec = run_benchmarks.run_task_job(
                    "steerability",
                    "gpt-6.2-sol",
                    "low",
                    "default",
                    "s2_override_l23_l25",
                    1,
                    source_codex_home=src_home,
                    codex_bin="codex",
                    taste_repo=None,
                )
            self.assertFalse(rec["score"]["passed"])
            self.assertIn("api failure", rec["score"]["execution_error"])

    def test_output_dir_contains_only_sanitized_json_and_never_auth_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_home = root / "src_home"
            out_dir = root / "out"
            src_home.mkdir()
            (src_home / "auth.json").write_text('{"token":"top-secret"}\n', encoding="utf-8")
            (src_home / "models_cache.json").write_text('{"models":[]}\n', encoding="utf-8")
            fake_stdout = (
                '{"type":"item.completed","item":{"type":"agent_message","text":"Checking."}}\n'
                '{"type":"item.completed","item":{"type":"agent_message","text":"- **A:** x, not y; ok.\\n- **B:** ok.\\n- **C:** ok."}}\n'
            )
            fake_proc = subprocess.CompletedProcess(["codex"], 0, stdout=fake_stdout, stderr="")
            with patch.object(harness, "run_cmd", return_value=(fake_proc, 0.2)):
                rc = run_benchmarks.main([
                    "--suite", "steerability",
                    "--models", "gpt-6.2-sol", "gpt-6.2-sol",
                    "--arms", "default", "default",
                    "--cases", "s2_override_l23_l25",
                    "--trials", "1",
                    "--codex-home", str(src_home),
                    "--output-dir", str(out_dir),
                ])
            self.assertEqual(rc, 0)
            files = list(out_dir.rglob("*"))
            self.assertEqual([p.name for p in files], ["steerability_results.json"])
            data = json.loads((out_dir / "steerability_results.json").read_text(encoding="utf-8"))
            self.assertEqual(len(data), 1)
            self.assertNotIn("top-secret", (out_dir / "steerability_results.json").read_text(encoding="utf-8"))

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
            self.assertTrue((root / "t3_noisy_review" / "docs_history.log").is_file())
            self.assertTrue((root / "t3_noisy_review" / "src" / "config.py").is_file())
            self.assertEqual(len(run_benchmarks.CODING_PROMPTS["t3_noisy_review"]), 2)
            mt_repo = root / "multiturn"
            run_benchmarks.create_multiturn_fixture(mt_repo)
            self.assertTrue((mt_repo / "AGENTS.md").is_file())
            self.assertTrue((mt_repo / "logs" / "shard_4.log").is_file())

    def test_parse_codex_jsonl_extracts_thread_id_messages_and_usage(self):
        sample = "\n".join([
            '{"type":"thread.started","thread_id":"thr_123"}',
            '{"type":"item.completed","item":{"type":"agent_message","text":"Checking repo."}}',
            '{"type":"item.completed","item":{"type":"agent_message","text":"Done."}}',
            '{"type":"turn.completed","usage":{"input_tokens":100,"output_tokens":20}}',
        ])
        parsed = harness.parse_codex_jsonl(sample)
        self.assertEqual(parsed["thread_id"], "thr_123")
        self.assertEqual(parsed["message_count"], 2)
        self.assertEqual(parsed["final_text"], "Done.")
        self.assertEqual(parsed["usage"]["output_tokens"], 20)


if __name__ == "__main__":
    unittest.main()
