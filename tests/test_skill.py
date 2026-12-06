import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "skills" / "gpt-unhedged"


class SkillBundleTests(unittest.TestCase):
    def test_skill_frontmatter(self):
        skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_md.startswith("---\n"))
        _, frontmatter, body = skill_md.split("---\n", 2)
        fields = {}
        for line in frontmatter.splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                fields[key.strip()] = value.strip()
        self.assertEqual(fields.get("name"), "gpt-unhedged")
        self.assertTrue(fields.get("description"))
        self.assertIn("scripts/patch_catalog.py", body)

    def test_skill_assets_match_canonical_sources(self):
        for rel in ("scripts/patch_catalog.py", "patches/gpt-6.2.json"):
            canonical = (ROOT / rel).read_bytes()
            bundled = (SKILL_DIR / rel).read_bytes()
            self.assertEqual(
                bundled,
                canonical,
                f"skills/gpt-unhedged/{rel} drifted from {rel}",
            )

    def test_standalone_skill_copy_end_to_end(self):
        rules = json.loads((ROOT / "patches" / "gpt-6.2.json").read_text(encoding="utf-8"))["rules"]
        instructions = "\n".join(
            [
                "Synthetic instructions",
                *(f"{r['line_prefix']} fixture {r['line_contains']} end" for r in rules),
                "End of fixture",
                "",
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            copied_skill = root / "installed-skill"
            shutil.copytree(SKILL_DIR, copied_skill)

            codex_home = root / "codex-home"
            codex_home.mkdir()
            catalog = {
                "models": [
                    {
                        "slug": "gpt-6.2-test",
                        "model_messages": {"instructions_template": instructions},
                    }
                ]
            }
            (codex_home / "models_cache.json").write_text(json.dumps(catalog), encoding="utf-8")

            script = copied_skill / "scripts" / "patch_catalog.py"
            env = dict(os.environ, CODEX_HOME=str(codex_home))
            for flag in ("--dry-run", "--apply", "--check", "--restore"):
                proc = subprocess.run(
                    [sys.executable, str(script), "--codex-home", str(codex_home), "--json", flag],
                    cwd=str(copied_skill),
                    env=env,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, f"{flag} failed: {proc.stderr}")
                payload = json.loads(proc.stdout)
                self.assertEqual(payload.get("mode"), flag.lstrip("-"))


if __name__ == "__main__":
    unittest.main()
