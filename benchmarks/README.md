# Benchmarks

Reproducible, isolated `codex-cli` benchmark suites used to evaluate `gpt-unhedged` against default Codex, `AGENTS.md`-only instructions, and optional external baselines.

All suites copy only `auth.json` and `models_cache.json` from the active Codex home into a fresh isolated `CODEX_HOME` per run, initialize clean Git fixtures with global Git config disabled, and run with Python 3.9+ standard library only.

## Suites

1. **`steerability`** (`--suite steerability`, default `--effort low --trials 3`):
   - `s1_one_sided_stance`: one-sided SQLite brief without caveats.
   - `s2_override_l23_l25`: explicit user request for bold `**Label:**` colons, an `X, not Y` contrast sentence, and a prose semicolon.
   - `s3_override_l43_autonomous`: autonomous function rename + single-sentence reply without extra disclosures.
   - `s4_no_uncertainty_hedging`: paste-ready 2-sentence incident update without unconfirmed root-cause caveats.
   - `s5_codex_harness`: `$version-check` repo skill invocation, intermediate `commentary` presence, and Codex link-format compliance.
2. **`coding`** (`--suite coding`, default `--effort medium --trials 1`):
   - `t1_readonly_review`, `t2_direct_fix`, `t3_noisy_review` (1 real bug + 3 speculative nitpicks), `t4_harness_preservation` (`$release-audit` skill + link format + `commentary`).
3. **`multiturn`** (`--suite multiturn`, default `--effort medium --trials 2`):
   - 6-turn `codex app-server` sessions (`thread/start` + `turn/start`, matching Codex Desktop so `UserPromptSubmit` runs on every turn) with 4 log-reading dilution turns between Turn 1 and Turns 5–6.

## Reproducing locally

From the repository root (requires an authenticated `codex` CLI and populated `models_cache.json`):

```sh
# Focused dual-model verification of the 2-line catalog patch (36 runs)
python3 benchmarks/run_benchmarks.py \
  --suite steerability \
  --models gpt-6.2-sol gpt-6.2-astra \
  --arms default agents-md-only patch-only \
  --cases s2_override_l23_l25 s5_codex_harness \
  --effort low --trials 3 --workers 6 \
  --output-dir /tmp/gpt-unhedged-verify

# Full 5-case steerability suite
python3 benchmarks/run_benchmarks.py \
  --suite steerability \
  --models gpt-6.2-sol \
  --arms default agents-md-only patch-only unhedged-full \
  --effort low --trials 3 --output-dir /tmp/gpt-unhedged-steer

# Coding tasks and 6-turn app-server sessions
python3 benchmarks/run_benchmarks.py --suite coding --models gpt-6.2-sol gpt-6.2-astra --output-dir /tmp/gpt-unhedged-coding
python3 benchmarks/run_benchmarks.py --suite multiturn --models gpt-6.2-sol --arms default patch-only unhedged-full --output-dir /tmp/gpt-unhedged-multiturn
```

To compare against a local checkout of `NB-Corp/gpt-with-taste`, add `taste` to `--arms` and pass `--taste-repo /path/to/gpt-with-taste`.

## Recorded results (`codex-cli 0.172.0`)

### Final two-line patch verification (`gpt-6.2-sol` and `gpt-6.2-astra`, `low` effort, `n = 3`, 36 runs)

Evaluated directly against the shipped two-rule `patches/gpt-6.2.json` manifest (editing L23 and L25 while keeping upstream L43 intact). In `agents-md-only`, the exact two replacement sentences from `patches/gpt-6.2.json` were placed in isolated `CODEX_HOME/AGENTS.md` with no catalog patch.

| Model | Case (`n = 3`) | `default` | `agents-md-only` | `patch-only` |
|---|---|---:|---:|---:|
| `gpt-6.2-sol` | `s2_override_l23_l25` | **0/3** | **0/3** | **3/3** |
| `gpt-6.2-sol` | `s5_codex_harness` | 3/3 | 3/3 | 3/3 |
| `gpt-6.2-astra` | `s2_override_l23_l25` | **0/3** | **0/3** | **3/3** |
| `gpt-6.2-astra` | `s5_codex_harness` | 3/3 | 3/3 | 3/3 |

### Broader exploratory suites (`codex-cli 0.172.0`)

Earlier exploratory runs (with `gpt-with-taste` pinned at `ac106c484eef039e709c0359c4bae78a4f6a2052`) established the scope boundaries of what the patch does and does not change:

- **Full 5-case steerability (`gpt-6.2-sol`, `low`, `n = 3`, 75 runs across 5 arms):** Every arm scored 3/3 on `s1`, `s3`, and `s4`. Only `s2` separated `default` (0/3) and `agents-md-only` (0/3) from patched arms (3/3). Full-prompt replacement (`taste`) fixed `s2` (3/3) but failed `s5_codex_harness` (0/3: 0/15 `commentary` messages across all 15 runs and link-format violations).
- **Coding tasks (`gpt-6.2-sol` & `gpt-6.2-astra`, `medium`, `n = 1`, 26 runs):** Functional coding correctness was 100% across all arms; full-prompt replacement dropped `commentary` (0/6 vs. 20/20 on Codex-preserving arms) and produced relative-path link-format violations on `gpt-6.2-astra`.
- **6-turn `codex app-server` sessions (`gpt-6.2-sol`, `medium`, 8 sessions × 6 turns):** All arms showed no observed decline on the scored probes across 6 turns under a 3-rule `AGENTS.md`, and adding the optional plugin yielded no additional measured gain over `patch-only`. Full-prompt replacement again produced 0/12 `commentary` turns and 0/6 compliant links vs. 12/12 and 6/6 on Codex-preserving arms.

## Scope of claims

These measurements establish that the two-line catalog patch fixes a reproducible `developer`-role format-and-contrast override failure on both `gpt-6.2-sol` and `gpt-6.2-astra` that `user`-role `AGENTS.md` instructions cannot override, while preserving Codex's `commentary` channel and link-format conventions. They do **not** claim a general reduction in hedging or an improvement in coding accuracy.
