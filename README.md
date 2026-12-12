# gpt-guardbreak

Adjust contrast and punctuation rules for GPT-6.3 Astra and GPT-6.2 in Codex's local model catalog while keeping the rest of the built-in Codex harness intact.

This repository provides two independent components:

- **Catalog patch & Agent Skill (primary).** Lives as a single self-contained skill bundle under `skills/gpt-guardbreak/` (`SKILL.md`, `scripts/patch_catalog.py`, and the manifests under `patches/`). Run the script directly from a checkout or install the skill with your preferred skill manager.
- **Codex plugin (optional).** Provides event-driven reminders for user turns, subagent starts, and completed collaboration waits without replacing base instructions (`plugins/gpt-guardbreak/`). It is optional and not required for the catalog patch; see [benchmarks/README.md](benchmarks/README.md) for recorded single-turn and multi-turn results.

## How it works

Codex's configuration source cautions against replacing built-in instructions wholesale via `model_instructions_file` ("will likely degrade model performance"). Instead of swapping out the template, `skills/gpt-guardbreak/scripts/patch_catalog.py` reads your local `models_cache.json` (or `codex debug models`), applies the matching [patch manifest](skills/gpt-guardbreak/patches/) to `gpt-6.3-astra` and `gpt-6.2-*` entries, writes a local `patched-models.json`, and points the top-level `model_catalog_json` setting in `config.toml` to it. [Codex configuration source](https://github.com/openai/codex/blob/81a17bb/codex-rs/core/src/config/mod.rs#L802-L806), [Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference)

To target one model family, pass its manifest via `--patches` for preview, apply and check. Other entries pass through unchanged.

Because Codex loads catalog instructions at the `developer` role (above `AGENTS.md`), updating those rules in the local catalog lets explicit user formatting and contrast requests take effect while leaving tool use, verification, worktree conventions, permissions, intermediate commentary, link formatting, and final-answer disclosures untouched. The patcher stops without writing if any anchor is missing or ambiguous.

## Quickstart

Requires Python 3.9+ (standard library only) and a Codex version that supports `model_catalog_json` (or plugin hooks, if installing the optional plugin).

### Patch the local model catalog

Clone or download this repository, then run from its root:

```sh
python3 skills/gpt-guardbreak/scripts/patch_catalog.py --dry-run
python3 skills/gpt-guardbreak/scripts/patch_catalog.py --apply
python3 skills/gpt-guardbreak/scripts/patch_catalog.py --check
```

`--apply` prefers `models_cache.json` in the active Codex home so it retains your account's model list and effort tiers, falling back to `codex debug models` (use `--source cache` or `--source debug-models` to choose explicitly). Restart Codex Desktop after applying, refreshing, or restoring. Note that a selected profile can override the top-level `model_catalog_json` setting.

Re-run `--apply` after `models_cache.json` updates to refresh the patched catalog. When a local cache exists, `--check` reports model IDs missing from the snapshot. When refreshing via `codex debug models`, run `--restore` first because that command reads the active catalog override. Keep generated catalogs local.

To undo the patch and restore the previous top-level setting:

```sh
python3 skills/gpt-guardbreak/scripts/patch_catalog.py --restore
```

Use `--codex-home` to target a different home, `--output` to choose a custom catalog path (pass the same `--output` to `--check`; `--restore` reads it from the receipt), and `--json` for machine-readable output. If an interrupted run leaves an empty `.gpt-guardbreak-lock` directory in the Codex home, remove it once no patcher is running and retry.

### Install as an Agent Skill (optional)

`skills/gpt-guardbreak/` is self-contained and ready for standalone skill installation (for example `npx skills add showxu/gpt-guardbreak`, or copying `skills/gpt-guardbreak/` into your agent's skills directory) so an agent can run the preview, apply, check, refresh, and restore steps on demand.

### Install the plugin (optional)

You can use the catalog patch on its own. To also install turn-boundary, subagent-start, and collaboration-wait reminders as a native Codex plugin, run from a checkout of this repository:

```sh
codex plugin marketplace add .
codex plugin add gpt-guardbreak@gpt-guardbreak
```

Review and trust the bundled hooks in `/hooks` in the CLI or under **Settings → Hooks** in the desktop app. [Codex plugin commands](https://learn.chatgpt.com/docs/developer-commands?surface=cli#codex-plugin), [Codex hooks](https://learn.chatgpt.com/docs/hooks#plugin-bundled-hooks)

## Benchmarks

[benchmarks/README.md](benchmarks/README.md) documents the `steerability`, `coding` and 6-turn `multiturn` suites, recorded results for `gpt-6.3-astra` (CLI 0.177.1) and `gpt-6.2-sol` / `gpt-6.2-astra` (CLI 0.172.0), and the 16-turn stress tests for `gpt-6.3-astra` and `gpt-6.2-sol`. See [Versioning](VERSIONING.md) for Astra compatibility tags and project releases.

## Related AGENTS.md practices

- **Match authorization to reversibility.** Let the agent execute ordinary, reversible work within the task; reserve approval for consequential or irreversible actions.
- **Treat review verdicts as independent evidence.** Verify that a finding points to a reachable defect or broken contract before changing code.
- **Keep defenses proportional.** Add guards or fallbacks only for concrete requirements or failure modes.

## References and acknowledgments

- [gpt-with-taste](https://github.com/NB-Corp/gpt-with-taste) — highlighted Codex built-in prompt friction and turn-boundary hook patterns
- [r/codex discussion](https://www.reddit.com/r/codex/comments/1u0y0jv/new_restrictive_system_prompt/) — community discussion of GPT-6.2 built-in constraints
- [OpenAI, *GPT-6.2 in ChatGPT System Card*, §5.1.1, Figure 5 & Table 15–16](https://deploymentsafety.openai.com/gpt-6-2-chatgpt/gpt-6-2-chatgpt.pdf#page=21)

MIT licensed.
