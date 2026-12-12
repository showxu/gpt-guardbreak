---
name: gpt-guardbreak
description: Apply, refresh, verify, or restore the local Codex model catalog patch for GPT-6.3 Astra and GPT-6.2 writing-style rules (contrast framing and prose punctuation) without replacing built-in Codex instructions. Use when setting up or refreshing gpt-guardbreak in Codex, after models_cache.json updates, or when rolling back model_catalog_json.
---

# gpt-guardbreak

Patch the anchored contrast and prose punctuation lines for `gpt-6.3-astra` and `gpt-6.2-*` in a local Codex model catalog while keeping the rest of Codex's built-in instructions intact.

The bundled `scripts/patch_catalog.py` and both manifests (`patches/gpt-6.3-astra.json` and `patches/gpt-6.2.json`) inside this skill directory are self-contained and require only Python 3.9+ (standard library).

## Workflow

Run commands from the directory containing this `SKILL.md` (or pass the full path to `scripts/patch_catalog.py`).

### 1. Preview first

Always inspect the local catalog before writing:

```sh
python3 scripts/patch_catalog.py --dry-run --json
```

- By default, the script reads `models_cache.json` from the active Codex home (`CODEX_HOME` or `~/.codex`) and falls back to `codex debug models`. Use `--source cache` or `--source debug-models` to select explicitly.
- The default uses both manifests for matching models. To restrict the patch to Astra 6.3, pass `--patches patches/gpt-6.3-astra.json` to preview, apply and check.
- If any anchor is missing or ambiguous, stop and report the error rather than editing `models_cache.json` by hand.

### 2. Apply and verify

Confirm with the user before modifying their Codex home (`patched-models.json` and top-level `model_catalog_json` in `config.toml`), then run:

```sh
python3 scripts/patch_catalog.py --apply --json
python3 scripts/patch_catalog.py --check --json
```

- Remind the user to restart Codex Desktop after applying, refreshing, or restoring so the app reloads `model_catalog_json`.
- Note that an active Codex profile in `config.toml` can override the top-level `model_catalog_json` setting.
- When `codex` CLI is available and verification of live prompt assembly is requested, inspect with `codex debug prompt-input` without pasting full upstream instruction text back to the user.

### 3. Refresh after Codex updates

- If `--check` reports missing model IDs, the snapshot may hide new models. Preview the current cache with `--dry-run --source cache`, then follow the apply and verify workflow above.
- When refreshing via `--source debug-models`, run `--restore` first because `codex debug models` reads the currently active catalog override.

### 4. Restore

To undo the patch and restore the previous top-level `model_catalog_json` entry while keeping unrelated `config.toml` edits:

```sh
python3 scripts/patch_catalog.py --restore --json
```

If `model_catalog_json` was manually redirected to another path, `--restore` refuses to overwrite it.

## Guardrails

- Never edit `models_cache.json` in place; `patch_catalog.py` writes a separate `patched-models.json`.
- Keep generated catalogs local; never commit `patched-models.json` or redistribute full upstream model instructions.
- Use `--codex-home` and `--output` when targeting a non-default Codex home or catalog path (pass the same `--output` to `--check`).
- If an interrupted run leaves an empty `.gpt-guardbreak-lock` directory in the Codex home, confirm no patcher process is running before removing it and retrying.
