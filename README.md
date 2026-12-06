# gpt-unhedged

Reduce defensive hedging in GPT-6.2 while preserving the Codex harness.

Use either layer on its own or install both:

- **Catalog patch.** Replaces three lines governing contrast framing, punctuation, and final-answer disclosures in the local catalog's `gpt-6.2-*` entries.
- **Codex plugin.** Adds short guidance at user turns, subagent starts, and completed collaboration waits. It works independently of the catalog patch and leaves the base instructions in place.

## Why three lines?

OpenAI's GPT-6.2 in ChatGPT System Card reports steerability pass rates of **61.4% → 60.6% → 48.6%** for GPT-5.6 Sol, GPT-6 Sol, and GPT-6.2 Sol on its targeted ChatGPT cases. Those figures describe OpenAI's evaluation. The effect of this patch on that evaluation is unmeasured. [OpenAI, *GPT-6.2 in ChatGPT System Card*, §5.1.1.1, Figure 5, printed p. 20](https://deploymentsafety.openai.com/gpt-6-2-chatgpt/gpt-6-2-chatgpt.pdf#page=21)

Codex's configuration source discourages replacing the built-in instructions through `model_instructions_file` ("will likely degrade model performance"). On `codex-cli 0.172.0`, the inspected `gpt-6.2-*` instruction template spans 201 lines; the catalog patch edits 3 lines and retains the other 198 lines of built-in guidance, including tool use, editing and verification, worktree conventions, permissions, and user communication (lengths can vary across catalog versions). The three anchors come from GPT-6.2 instructions, so the patch is scoped to the `gpt-6.2-` slug prefix and stops if any anchor is missing or ambiguous. [Codex configuration source](https://github.com/openai/codex/blob/81a17bb/codex-rs/core/src/config/mod.rs#L802-L806)

## Quickstart

Requires Python 3.9+ and a Codex version that supports plugin hooks or a local model catalog, depending on which layer you use.

### Install the plugin

```sh
codex plugin marketplace add .
codex plugin add gpt-unhedged@gpt-unhedged
```

Run these commands from a checkout of this repository. Review the installed hooks in `/hooks` in the CLI or under **Settings → Hooks** in the desktop app. [Codex plugin commands](https://learn.chatgpt.com/docs/developer-commands?surface=cli#codex-plugin), [Codex hooks](https://learn.chatgpt.com/docs/hooks#plugin-bundled-hooks)

### Patch the local model catalog

Clone or download this repository, then run these commands from its root:

```sh
python3 scripts/patch_catalog.py --dry-run
python3 scripts/patch_catalog.py --apply
python3 scripts/patch_catalog.py --check
```

The patcher prefers `models_cache.json` in the active Codex home so it retains the account's model list and effort tiers. It falls back to `codex debug models`. Use `--source cache` or `--source debug-models` to choose explicitly. `--apply` writes `patched-models.json` and sets the top-level `model_catalog_json` in `config.toml`. Restart Codex Desktop after you apply, refresh, or restore the catalog. A selected profile can override the top-level setting. [Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference)

Run `--apply` again after the source cache updates to refresh the patched catalog. If you refresh through `codex debug models`, restore first because that command reads the configured catalog override. If the patch reports a missing anchor, inspect the reported model and field before applying. Keep generated catalogs local.

To undo the patch and restore the previous top-level setting, run:

```sh
python3 scripts/patch_catalog.py --restore
```

Use `--codex-home` to select a different home. If you applied with `--output`, give `--check` the same output path. Restore reads that path from the receipt. Use `--json` for scriptable summaries.

If a killed patcher leaves an empty `.gpt-unhedged-lock` directory in the Codex home, remove it once no patcher is running, then retry or restore.

## Audit your AGENTS.md

- **Match authorization to reversibility.** Let the agent make ordinary, reversible decisions within the task. Reserve approval for consequential or irreversible actions.
- **Treat review verdicts as independent evidence.** Tie each finding to a reachable defect or a broken contract before deciding to change the code.
- **Keep defenses proportional.** Add a guard or fallback when a concrete failure demands it. Keep the normal path easy to read and test.

## Prior art and acknowledgments

Thanks to `NB-Corp/gpt-with-taste` for highlighting friction in the Codex prompt and demonstrating turn-boundary hooks. Its `model_instructions_file` approach supplies a full replacement prompt. This project's catalog layer edits three lines per matching model, and its plugin supplies additional context at specific events. Thanks also to the `r/codex` community for discussions about the effects of restrictive prompts. [gpt-with-taste](https://github.com/NB-Corp/gpt-with-taste), [r/codex discussion](https://www.reddit.com/r/codex/comments/1u0y0jv/new_restrictive_system_prompt/)

MIT licensed.
