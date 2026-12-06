# gpt-unhedged

Adjust selected GPT-6.2 writing-style rules in Codex's local model catalog while keeping the rest of the built-in Codex harness intact.

This repository provides three ways to use the patch and optional hooks:

- **Catalog patch (primary).** Updates the contrast/scope framing and prose punctuation rules in local `gpt-6.2-*` catalog entries (`patches/gpt-6.2.json`) via `scripts/patch_catalog.py`.
- **Agent Skill (optional).** Packages `scripts/patch_catalog.py`, `patches/gpt-6.2.json`, and the apply/verify/restore workflow as a self-contained skill under `skills/gpt-unhedged/`.
- **Codex plugin (optional).** Provides event-driven reminders for user turns, subagent starts, and completed collaboration waits without replacing base instructions. It is optional and not required for the catalog patch; see [benchmarks/README.md](benchmarks/README.md) for recorded single-turn and multi-turn results.

## How it works

Codex's configuration source cautions against replacing built-in instructions wholesale via `model_instructions_file` ("will likely degrade model performance"). Instead of swapping out the template, `scripts/patch_catalog.py` reads your local `models_cache.json` (or `codex debug models`), applies the anchored replacements in `patches/gpt-6.2.json` to `gpt-6.2-*` entries only, writes a local `patched-models.json`, and points the top-level `model_catalog_json` setting in `config.toml` to it. [Codex configuration source](https://github.com/openai/codex/blob/81a17bb/codex-rs/core/src/config/mod.rs#L802-L806), [Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference)

Because Codex loads catalog instructions at the `developer` role (above `AGENTS.md`), updating those rules in the local catalog lets explicit user formatting and contrast requests take effect while leaving tool use, verification, worktree conventions, permissions, intermediate commentary, link formatting, and final-answer disclosures untouched. The patcher stops without writing if any anchor is missing or ambiguous.

## Quickstart

Requires Python 3.9+ (standard library only) and a Codex version that supports `model_catalog_json` (or plugin hooks, if installing the optional plugin).

### Patch the local model catalog

Clone or download this repository, then run from its root:

```sh
python3 scripts/patch_catalog.py --dry-run
python3 scripts/patch_catalog.py --apply
python3 scripts/patch_catalog.py --check
```

`--apply` prefers `models_cache.json` in the active Codex home so it retains your account's model list and effort tiers, falling back to `codex debug models` (use `--source cache` or `--source debug-models` to choose explicitly). Restart Codex Desktop after applying, refreshing, or restoring. Note that a selected profile can override the top-level `model_catalog_json` setting.

Re-run `--apply` after `models_cache.json` updates to refresh the patched catalog. When refreshing via `codex debug models`, run `--restore` first because that command reads the active catalog override. Keep generated catalogs local.

To undo the patch and restore the previous top-level setting:

```sh
python3 scripts/patch_catalog.py --restore
```

Use `--codex-home` to target a different home, `--output` to choose a custom catalog path (pass the same `--output` to `--check`; `--restore` reads it from the receipt), and `--json` for machine-readable output. If an interrupted run leaves an empty `.gpt-unhedged-lock` directory in the Codex home, remove it once no patcher is running and retry.

### Install as an Agent Skill (optional)

`skills/gpt-unhedged/` is a self-contained Agent Skill bundle containing `SKILL.md`, `scripts/patch_catalog.py`, and `patches/gpt-6.2.json`. You can install it with your preferred skill installer (for example `npx skills add showxu/gpt-unhedged`) or copy `skills/gpt-unhedged/` into your agent's skills directory so an agent can run the preview, apply, check, refresh, and restore steps on demand.

### Install the plugin (optional)

You can use the catalog patch on its own. To also install turn-boundary, subagent-start, and collaboration-wait reminders as a native Codex plugin, run from a checkout of this repository:

```sh
codex plugin marketplace add .
codex plugin add gpt-unhedged@gpt-unhedged
```

Review and trust the bundled hooks in `/hooks` in the CLI or under **Settings → Hooks** in the desktop app. [Codex plugin commands](https://learn.chatgpt.com/docs/developer-commands?surface=cli#codex-plugin), [Codex hooks](https://learn.chatgpt.com/docs/hooks#plugin-bundled-hooks)

## Benchmarks

Reproducible evaluation scripts (`steerability`, `coding`, and 6-turn `multiturn` suites) and recorded `codex-cli 0.172.0` measurements—including the dual-model `gpt-6.2-sol` / `gpt-6.2-astra` (`low` effort) verification and a 16-turn `gpt-6.2-sol` (`low` effort) `codex app-server` stress test—are documented in [benchmarks/README.md](benchmarks/README.md).

## Related AGENTS.md practices

- **Match authorization to reversibility.** Let the agent execute ordinary, reversible work within the task; reserve approval for consequential or irreversible actions.
- **Treat review verdicts as independent evidence.** Verify that a finding points to a reachable defect or broken contract before changing code.
- **Keep defenses proportional.** Add guards or fallbacks only for concrete requirements or failure modes.

## References and acknowledgments

- [gpt-with-taste](https://github.com/NB-Corp/gpt-with-taste) — highlighted Codex built-in prompt friction and turn-boundary hook patterns
- [r/codex discussion](https://www.reddit.com/r/codex/comments/1u0y0jv/new_restrictive_system_prompt/) — community discussion of GPT-6.2 built-in constraints
- [OpenAI, *GPT-6.2 in ChatGPT System Card*, §5.1.1.1, Figure 5](https://deploymentsafety.openai.com/gpt-6-2-chatgpt/gpt-6-2-chatgpt.pdf#page=21)

MIT licensed.
