# Repository guide

- The Codex marketplace lives in `.agents/plugins/`. The plugin owns hook routing in `plugins/gpt-unhedged/hooks/` and original context in `plugins/gpt-unhedged/prompts/`.
- The patch manifest in `patches/` owns instruction anchors and replacements. `scripts/patch_catalog.py` owns catalog edits and restoration of the top-level Codex config entry.
- `benchmarks/` holds reproducible opt-in Codex evaluation scripts and recorded summaries. Keep benchmark unit tests in `tests/test_benchmarks.py` offline and network-free.
- Keep the plugin, patcher, benchmarks, and tests compatible with Python 3.9+ using only the standard library. Run `python3 -m unittest discover -s tests -v` from the repository root.
- Use synthetic catalog fixtures. Keep private repository details, personal identifiers and workflows, machine-specific paths, generated catalogs, and full upstream instructions out of public artifacts. Only the short anchors in the patch manifest may quote upstream instructions.
