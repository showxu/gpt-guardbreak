import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "skills" / "gpt-guardbreak"
SCRIPT = SKILL_DIR / "scripts" / "patch_catalog.py"
_SPEC = importlib.util.spec_from_file_location("patch_catalog", SCRIPT)
patch_catalog = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(patch_catalog)
PATCHES = json.loads((SKILL_DIR / "patches" / "gpt-6.2.json").read_text(encoding="utf-8"))
RULES = PATCHES["rules"]
SYNTHETIC_LINES = [f"{r['line_prefix']} fixture {r['line_contains']} end" for r in RULES]
INSTRUCTIONS = "\r\n".join(["Synthetic instructions", *SYNTHETIC_LINES, "End of fixture", ""])
EXPECTED = "\r\n".join(["Synthetic instructions", *(r["replacement"] for r in RULES), "End of fixture", ""])
OTHER_MODEL = r'{ "slug":"gpt-6.3-test", "example":"\u0065 \/" }'


class CatalogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.cache = self.home / "models_cache.json"
        self.output = self.home / "patched-models.json"
        self.config = self.home / "config.toml"
        self.receipt = self.home / ".gpt-guardbreak-receipt.json"
        self.models = [
            {"slug": "gpt-6.2-test-a", "base_instructions": INSTRUCTIONS,
             "model_messages": {"instructions_template": INSTRUCTIONS, "personalities": ["brief"]},
             "efforts": ["low", "high"]},
            {"slug": "gpt-6.2-test-b", "base_instructions": INSTRUCTIONS},
        ]
        self.write_cache()

    def write_cache(self):
        models = ",\n ".join([*(json.dumps(model) for model in self.models), OTHER_MODEL])
        raw = '{ "note" : "\\u0078", "models": [\n ' + models + "\n] }\r\n"
        self.cache.write_bytes(raw.encode("utf-8"))

    def run_cli(self, *args, ok=True, codex_home_flag=True):
        env = dict(os.environ, CODEX_HOME=str(self.home))
        command = [sys.executable, str(SCRIPT)]
        if codex_home_flag:
            command.extend(["--codex-home", str(self.home)])
        result = subprocess.run(
            [*command, "--json", *args], env=env, text=True, capture_output=True, check=False,
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def assert_no_changes(self):
        self.assertFalse(self.output.exists())
        self.assertFalse(self.receipt.exists())
        self.assertFalse(self.config.exists())

    def test_default_and_explicit_dry_run(self):
        for options in ((), ("--dry-run", "--source", "cache")):
            result = self.run_cli(*options)
            self.assertEqual(result["mode"], "dry-run")
            self.assertEqual(result["models"], 2)
            self.assertEqual(result["replacements"], 6)
            self.assert_no_changes()

    def test_patches_both_fields_and_preserves_every_other_byte(self):
        original = self.cache.read_bytes()
        self.run_cli("--apply")
        expected = original.replace(json.dumps(INSTRUCTIONS).encode(), json.dumps(EXPECTED).encode())
        self.assertEqual(self.output.read_bytes(), expected)
        self.assertEqual(self.cache.read_bytes(), original)
        self.run_cli("--check")

    def test_mixed_catalog_patches_astra_and_preserves_other_63_models(self):
        rules = json.loads((SKILL_DIR / "patches" / "gpt-6.3-astra.json").read_text())["rules"]
        prefix = "Synthetic opening\n"
        tail = "\nSynthetic disclosure\n"
        source = prefix + "\n".join(f"{r['line_prefix']} example {r['line_contains']}" for r in rules) + tail
        expected = prefix + "\n".join(r["replacement"] for r in rules) + tail
        self.models.append({"slug": "gpt-6.3-astra", "base_instructions": source,
                            "model_messages": {"instructions_template": source}})
        self.models.append({"slug": "gpt-6.3-astra-test", "base_instructions": source})
        self.write_cache()
        before = self.cache.read_bytes()
        self.assertEqual(self.run_cli("--dry-run")["replacements"], 10)
        self.assertEqual(self.run_cli("--apply")["models"], 3)
        patched = json.loads(self.output.read_text())["models"]
        self.assertEqual(patched[1]["base_instructions"], EXPECTED)
        self.assertEqual(patched[2]["base_instructions"], expected)
        self.assertEqual(patched[2]["model_messages"]["instructions_template"], expected)
        self.assertEqual(patched[3], self.models[-1])
        self.assertIn(OTHER_MODEL.encode(), self.output.read_bytes())
        self.assertEqual(self.cache.read_bytes(), before)
        self.run_cli("--check")
        self.run_cli("--restore")

    def test_astra_anchor_failure_blocks_entire_catalog(self):
        self.models.append({"slug": "gpt-6.3-astra", "base_instructions": INSTRUCTIONS})
        self.write_cache()
        self.assertIn("gpt-6.3-astra", self.run_cli("--apply", ok=False).stderr)
        self.assert_no_changes()

    def test_explicit_manifest_selects_only_one_generation(self):
        self.models.append({"slug": "gpt-6.3-astra", "base_instructions": "other template"})
        self.write_cache()
        args = ("--patches", str(SKILL_DIR / "patches" / "gpt-6.2.json"))
        self.assertEqual(self.run_cli("--apply", *args)["models"], 2)
        self.run_cli("--check", *args)
        self.assertEqual(json.loads(self.output.read_text())["models"][2], self.models[-1])
        self.assertIn("gpt-6.3-astra", self.run_cli("--check", ok=False).stderr)

    def test_check_reports_new_model_hidden_by_old_snapshot(self):
        self.run_cli("--apply")
        original = self.output.read_bytes()
        self.models.append({"slug": "gpt-6.3-astra", "base_instructions": "new template"})
        self.write_cache()
        self.assertIn("gpt-6.3-astra", self.run_cli("--check", ok=False).stderr)
        self.assertEqual(self.output.read_bytes(), original)

    def test_manifest_requires_one_unambiguous_selector(self):
        path = self.home / "ambiguous.json"
        path.write_text(json.dumps(dict(PATCHES, target_slug="gpt-6.3-astra")))
        self.assertIn("exactly one", self.run_cli("--patches", str(path), ok=False).stderr)
        self.assert_no_changes()

    def test_check_accepts_unrelated_line_containing_anchor_fragment(self):
        unrelated = f"Synthetic note: {RULES[0]['line_contains']}\r\n"
        self.models[1]["base_instructions"] += unrelated
        self.write_cache()
        self.run_cli("--apply")
        instructions = json.loads(self.output.read_text())["models"][1]["base_instructions"]
        self.assertEqual(instructions, EXPECTED + unrelated)
        self.run_cli("--check")

    def test_missing_and_duplicate_anchors_fail_before_writing(self):
        for variant, count in (("", 0), (SYNTHETIC_LINES[0] + "\n" + SYNTHETIC_LINES[0], 2)):
            with self.subTest(count=count):
                self.models[0]["model_messages"]["instructions_template"] = INSTRUCTIONS.replace(
                    SYNTHETIC_LINES[0], variant,
                )
                self.write_cache()
                error = self.run_cli("--apply", ok=False).stderr
                for expected in ("gpt-6.2-test-a", "model_messages.instructions_template",
                                 "scope-and-contrast-framing", str(count)):
                    self.assertIn(expected, error)
                self.assert_no_changes()

    def test_no_target_models_fails(self):
        self.models.clear()
        self.write_cache()
        self.assertIn("gpt-6.2-", self.run_cli("--apply", ok=False).stderr)
        self.assert_no_changes()

    def test_check_fails_if_catalog_missing_original_or_tampered(self):
        self.run_cli("--check", ok=False)
        self.run_cli("--apply")
        patched = self.output.read_bytes()
        for bad in (b"{", self.cache.read_bytes(),
                    patched.replace(json.dumps(EXPECTED).encode(), b'"incomplete"', 1)):
            with self.subTest(bad=bad[:25]):
                self.output.write_bytes(bad)
                self.run_cli("--check", ok=False)
        self.output.write_bytes(patched)
        self.config.write_text('model_catalog_json = "different.json"\n')
        self.run_cli("--check", ok=False)
        self.run_cli("--restore", ok=False)
        self.assertTrue(self.output.is_file())
        self.assertTrue(self.receipt.is_file())

    def test_config_escaping_comments_multiline_and_tables_round_trip(self):
        original = (
            b'# user settings\r\n'
            b'notes = """first line\r\n[inside-string]\r\n'
            b'model_catalog_json = "inside-string"\r\nend"""\r\n'
            b"array = [\r\n  ['a', '#b'], # inline comment\r\n]\r\n"
            b"'model_catalog_json' \t= 'prior catalog.json' \t# keep this\r\n"
            b'\r\n[profiles.demo]\r\nmodel_catalog_json = "profile.json"\r\n'
        )
        self.config.write_bytes(original)
        output = self.home / 'catalog "special".json'
        self.run_cli("--apply", "--output", str(output))
        expected = original.replace(b"'prior catalog.json'", json.dumps(str(output)).encode())
        self.assertEqual(self.config.read_bytes(), expected)
        self.assertEqual(json.loads(self.receipt.read_text())["previous_value"], "'prior catalog.json'")
        self.run_cli("--check", "--output", str(output))
        self.run_cli("--restore")
        self.assertEqual(self.config.read_bytes(), original)
        self.assertFalse(output.exists())
        self.assertFalse(self.receipt.exists())

    def test_restore_when_config_key_was_absent_preserves_later_edits(self):
        original = b'# comment\n\n[profiles.demo]\nmodel_catalog_json = "profile.json"'
        self.config.write_bytes(original)
        self.run_cli("--apply")
        self.assertIsNone(json.loads(self.receipt.read_text())["previous_value"])
        added = b'\nmodel = "another-model"\n'
        self.config.write_bytes(self.config.read_bytes() + added)
        self.run_cli("--restore")
        self.assertEqual(self.config.read_bytes(), original + added)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.receipt.exists())

    def test_restore_when_config_was_absent(self):
        self.run_cli("--apply")
        self.assertTrue(self.config.is_file())
        self.run_cli("--restore")
        self.assert_no_changes()

    def test_apply_preserves_config_edit_during_catalog_write(self):
        original = 'model = "before"\nmodel_catalog_json = "previous.json"\n'
        concurrent = original.replace('"before"', '"after"')
        self.config.write_text(original)
        atomic_write = patch_catalog.atomic_write

        def write_with_config_edit(path, text, **kwargs):
            if path == self.output:
                self.config.write_text(concurrent)
            atomic_write(path, text, **kwargs)

        patched, _, _ = patch_catalog.patch_text(
            self.cache.read_text(), [PATCHES],
        )
        with patch.object(patch_catalog, "atomic_write", side_effect=write_with_config_edit):
            patch_catalog.apply_catalog(self.home, self.output, patched, ())

        expected = concurrent.replace('"previous.json"', json.dumps(str(self.output)))
        self.assertEqual(self.config.read_text(), expected)
        self.run_cli("--check")
        self.run_cli("--restore")
        self.assertEqual(self.config.read_text(), concurrent)

    def test_apply_refuses_config_edit_after_final_read(self):
        concurrent = 'model = "updated"\n'
        atomic_write = patch_catalog.atomic_write

        def write_with_config_edit(path, text, **kwargs):
            if path == self.config:
                self.config.write_text(concurrent)
            atomic_write(path, text, **kwargs)

        with patch.object(patch_catalog, "atomic_write", side_effect=write_with_config_edit):
            with self.assertRaisesRegex(ValueError, "config.toml changed during apply"):
                patch_catalog.apply_catalog(self.home, self.output, "{}", ())

        self.assertEqual(self.config.read_text(), concurrent)
        self.run_cli("--restore")
        self.assertEqual(self.config.read_text(), concurrent)

    def test_reapply_keeps_original_receipt_and_refreshes(self):
        original = b'model_catalog_json = "previous.json"'
        self.config.write_bytes(original)
        self.run_cli("--apply")
        receipt = self.receipt.read_bytes()
        self.models[0]["efforts"].append("medium")
        self.write_cache()
        self.run_cli("--apply")
        self.assertEqual(self.receipt.read_bytes(), receipt)
        self.assertEqual(json.loads(self.output.read_text())["models"][0]["efforts"][-1], "medium")
        self.run_cli("--restore")
        self.assertEqual(self.config.read_bytes(), original)

    def test_refuses_to_overwrite_unmanaged_output_or_cache(self):
        self.output.write_bytes(b'unmanaged')
        self.run_cli("--apply", ok=False)
        self.assertEqual(self.output.read_bytes(), b'unmanaged')
        original_cache = self.cache.read_bytes()
        self.run_cli("--apply", "--output", str(self.cache), ok=False)
        self.assertEqual(self.cache.read_bytes(), original_cache)
        self.assertFalse(self.config.exists())
        self.assertFalse(self.receipt.exists())

    def test_existing_operation_excludes_other_writers(self):
        (self.home / ".gpt-guardbreak-lock").mkdir()
        self.assertIn("another catalog operation", self.run_cli("--apply", ok=False).stderr)
        self.assert_no_changes()

    def test_restore_cleans_up_an_apply_interrupted_before_config_update(self):
        original = b'# unchanged during interrupted apply\n'
        self.config.write_bytes(original)
        self.receipt.write_text(json.dumps({
            "previous_value": None,
            "catalog_path": str(self.output),
            "config_existed": True,
        }))
        self.output.write_bytes(b'generated catalog')
        self.run_cli("--restore")
        self.assertEqual(self.config.read_bytes(), original)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.receipt.exists())

    @unittest.skipIf(os.name == "nt", "the fixture is a POSIX executable")
    def test_debug_models_fallback_uses_selected_codex_home(self):
        fake = self.home / "fake-codex"
        fake.write_text(
            f"#!{sys.executable}\n"
            "import os, pathlib, sys\n"
            "assert sys.argv[1:] == ['debug', 'models']\n"
            "sys.stdout.buffer.write((pathlib.Path(os.environ['CODEX_HOME']) / 'debug.json').read_bytes())\n"
        )
        fake.chmod(0o700)
        self.cache.rename(self.home / "debug.json")
        result = self.run_cli("--codex-bin", str(fake), codex_home_flag=False)
        self.assertEqual(result["source"], "debug-models")
        self.assert_no_changes()

    def test_patches_template_only_cache_without_base_instructions(self):
        cache_shaped = json.dumps({
            "models": [
                {
                    "slug": "gpt-6.2-sol",
                    "base_instructions": None,
                    "model_messages": {"instructions_template": INSTRUCTIONS},
                },
                {
                    "slug": "gpt-6.2-astra",
                    "model_messages": {"instructions_template": INSTRUCTIONS},
                },
                {
                    "slug": "gpt-6.1-terra",
                    "model_messages": {"instructions_template": INSTRUCTIONS},
                },
            ]
        }, indent=2) + "\n"
        self.cache.write_text(cache_shaped)
        result = self.run_cli("--apply")
        self.assertEqual(result["models"], 2)
        self.assertEqual(result["replacements"], 4)
        check = self.run_cli("--check")
        self.assertEqual(check["models"], 2)
        self.assertEqual(check["replacements"], 4)
        loaded = json.loads(self.output.read_text())
        self.assertIsNone(loaded["models"][0]["base_instructions"])
        self.assertEqual(loaded["models"][0]["model_messages"]["instructions_template"], EXPECTED)
        self.assertNotIn("base_instructions", loaded["models"][1])
        self.assertEqual(loaded["models"][1]["model_messages"]["instructions_template"], EXPECTED)
        self.assertEqual(loaded["models"][2]["model_messages"]["instructions_template"], INSTRUCTIONS)
        self.run_cli("--restore")
        self.assertFalse(self.output.exists())
        self.assertFalse(self.receipt.exists())
