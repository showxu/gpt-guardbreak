# Repository guide

- The Codex marketplace lives in `.agents/plugins/`. The plugin owns hook routing in `plugins/gpt-unhedged/hooks/` and original context in `plugins/gpt-unhedged/prompts/`.
- The patch manifest in `patches/` owns instruction anchors and replacements. `scripts/patch_catalog.py` owns catalog edits and restoration of the top-level Codex config entry.
- Keep the plugin, patcher, and tests compatible with Python 3.9+ using only the standard library. Run `python3 -m unittest discover -s tests -v` from the repository root.
- Use synthetic catalog fixtures. Keep private repository details, personal identifiers and workflows, machine-specific paths, generated catalogs, and full upstream instructions out of public artifacts. Only the short anchors in the patch manifest may quote upstream instructions.
