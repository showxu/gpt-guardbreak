# Repository guide

- The Codex marketplace lives in `.agents/plugins/`. The plugin owns hook routing in `plugins/gpt-guardbreak/hooks/` and original context in `plugins/gpt-guardbreak/prompts/`.
- `skills/gpt-guardbreak/` is the single canonical source for the Agent Skill (`SKILL.md`), patch manifest (`patches/gpt-6.2.json`), and patcher (`scripts/patch_catalog.py`). Do not duplicate `scripts/` or `patches/` at the repository root.
- `benchmarks/` holds reproducible opt-in Codex evaluation scripts and recorded summaries. Keep benchmark unit tests in `tests/test_benchmarks.py` offline and network-free.
- Keep the plugin, patcher, benchmarks, and tests compatible with Python 3.9+ using only the standard library. Run `python3 -m unittest discover -s tests -v` from the repository root.
- Use synthetic catalog fixtures. Keep private repository details, personal identifiers and workflows, machine-specific paths, generated catalogs, and full upstream instructions out of public artifacts. Only the short anchors in the patch manifest may quote upstream instructions.
