# gpt-unhedged

Relax overly rigid GPT-6.2 formatting and contrast bans in Codex while preserving the built-in Codex harness.

This repository provides two independent layers:

- **Catalog patch (primary).** Replaces two blanket writing prohibitions — contrast/scope framing and prose colon/semicolon bans — in the local catalog's `gpt-6.2-*` entries while keeping the rest of the Codex instructions intact.
- **Codex plugin (optional).** Exposes short reminders at user turns, subagent starts, and completed collaboration waits without replacing base instructions. It is optional and not required for the catalog patch; in earlier exploratory single-turn and 6-turn Codex suites (which used an earlier catalog patch and did not include a punctuation-and-contrast probe in the 6-turn session), enabling the plugin showed no additional measured gain over the catalog patch alone.

## Why two lines?

OpenAI's GPT-6.2 in ChatGPT System Card reports steerability pass rates of **61.4% → 60.6% → 48.6%** for GPT-5.6 Sol, GPT-6 Sol, and GPT-6.2 Sol on its targeted ChatGPT cases. Those figures describe OpenAI's evaluation; the effect of this repository on that evaluation is unmeasured. [OpenAI, *GPT-6.2 in ChatGPT System Card*, §5.1.1.1, Figure 5, printed p. 20](https://deploymentsafety.openai.com/gpt-6-2-chatgpt/gpt-6-2-chatgpt.pdf#page=21)

Codex's configuration source discourages replacing the built-in instructions through `model_instructions_file` ("will likely degrade model performance"). On `codex-cli 0.172.0`, the inspected `gpt-6.2-*` instruction template spans 201 lines; the catalog patch edits 2 lines and retains the other 199 lines of built-in guidance, including tool use, editing and verification, worktree conventions, permissions, intermediate commentary, link formatting, and final-answer flaw and decision disclosures (lengths can vary across catalog versions). Because `developer`-role catalog bans outrank `user`-role `AGENTS.md` instructions, relaxing those two rules directly in the local catalog lets explicit user format and contrast requests take effect without sacrificing the Codex harness. The two anchors come from GPT-6.2 instructions, so the patch is scoped to the `gpt-6.2-` slug prefix and stops if any anchor is missing or ambiguous. [Codex configuration source](https://github.com/openai/codex/blob/81a17bb/codex-rs/core/src/config/mod.rs#L802-L806)

## Quickstart

Requires Python 3.9+ and a Codex version that supports a local model catalog (or plugin hooks, if you choose to install the optional plugin).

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

### Install the plugin (optional)

Most users only need the catalog patch above. If you also want turn-boundary, subagent-start, or collaboration-wait reminders exposed through Codex's native plugin format, run these commands from a checkout of this repository:

```sh
codex plugin marketplace add .
codex plugin add gpt-unhedged@gpt-unhedged
```

Review the installed hooks in `/hooks` in the CLI or under **Settings → Hooks** in the desktop app. [Codex plugin commands](https://learn.chatgpt.com/docs/developer-commands?surface=cli#codex-plugin), [Codex hooks](https://learn.chatgpt.com/docs/hooks#plugin-bundled-hooks)

## Benchmarks

Reproducible benchmark scripts and recorded `codex-cli 0.172.0` results live in [benchmarks/README.md](benchmarks/README.md). On both `gpt-6.2-sol` and `gpt-6.2-astra` (`low` effort, `n = 3` per cell), explicit `**Label:**`, `X, not Y`, and semicolon requests scored **0/3** under default Codex and **0/3** when the exact patch sentences were placed in `AGENTS.md`, versus **3/3** with the two-line catalog patch while keeping `commentary` and Codex link formatting at **3/3**.

## Audit your AGENTS.md

- **Match authorization to reversibility.** Let the agent make ordinary, reversible decisions within the task. Reserve approval for consequential or irreversible actions.
- **Treat review verdicts as independent evidence.** Tie each finding to a reachable defect or a broken contract before deciding to change the code.
- **Keep defenses proportional.** Add a guard or fallback when a concrete failure demands it. Keep the normal path easy to read and test.

## Prior art and acknowledgments

Thanks to `NB-Corp/gpt-with-taste` for highlighting friction in the Codex prompt and demonstrating turn-boundary hooks. Its `model_instructions_file` approach supplies a full replacement prompt. This project's catalog layer edits two lines per matching model while preserving the built-in Codex harness, and exposes an optional plugin for event-driven reminders. Thanks also to the `r/codex` community for discussions about the effects of restrictive prompts. [gpt-with-taste](https://github.com/NB-Corp/gpt-with-taste), [r/codex discussion](https://www.reddit.com/r/codex/comments/1u0y0jv/new_restrictive_system_prompt/)

MIT licensed.
