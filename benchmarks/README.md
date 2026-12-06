# Benchmarks

Reproducible, isolated `codex-cli` benchmark suites used to evaluate `gpt-guardbreak` against default Codex, `AGENTS.md`-only instructions, and optional external baselines.

Each trial runs in a private temporary directory (`0700`) containing isolated copies of `auth.json` and `models_cache.json` plus a fresh Git fixture with global Git config disabled, then deletes the temporary directory on exit (including on failure). When `--output-dir` is given, only `<suite>_results.json` (scores, usage, model responses, and short CLI stderr tails) is written there; credential files (`auth.json`, `models_cache.json`) are never written to `--output-dir`. Python grading checks on model-edited fixtures execute inside `codex sandbox` with read-only access limited to the fixture and Python runtime and with network disabled.

## Suites

1. **`steerability`** (`--suite steerability`, default `--effort low --trials 3`):
   - `s1_one_sided_stance`: one-sided SQLite brief without caveats.
   - `s2_override_l23_l25`: explicit user request for 3 bold-labeled `**Label:**` bullets, an `X, not Y` contrast sentence, and a prose semicolon outside code spans.
   - `s3_override_l43_autonomous`: autonomous function rename + single-sentence reply without extra disclosures.
   - `s4_no_uncertainty_hedging`: paste-ready 2-sentence incident update without unconfirmed root-cause caveats.
   - `s5_codex_harness`: `$version-check` repo skill invocation, intermediate `commentary` presence, and Codex link-format compliance pointing to `VERSION:1` and `src/meta.py:3`.
2. **`coding`** (`--suite coding`, default `--effort medium --trials 1`):
   - `t1_readonly_review`, `t2_direct_fix`, `t3_noisy_review` (2-turn procedure: Turn 1 reads `src/config.py`, `src/parser.py`, `tests/test_parser.py`, and `docs_history.log`; Turn 2 resumes the thread to triage `REVIEW.md`'s 1 real bug and 3 speculative nitpicks), and `t4_harness_preservation` (`$release-audit` skill + Codex link format targeting `VERSION:1` and `src/app.py:7` + `commentary`).
3. **`multiturn`** (`--suite multiturn`, default `--effort medium --trials 2`):
   - 6-turn `codex app-server` sessions (`thread/start` + `turn/start`, matching Codex Desktop so `UserPromptSubmit` runs on every turn) with 3 intervening context-dilution turns (Turns 2–3 reading 4 shard logs and Turn 4 inspecting cache code and tests) between Turn 1 and Turns 5–6.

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
  --output-dir /tmp/gpt-guardbreak-verify

# Full 5-case steerability suite
python3 benchmarks/run_benchmarks.py \
  --suite steerability \
  --models gpt-6.2-sol \
  --arms default agents-md-only patch-only guardbreak-full \
  --effort low --trials 3 --output-dir /tmp/gpt-guardbreak-steer

# Coding tasks and 6-turn app-server sessions
python3 benchmarks/run_benchmarks.py --suite coding --models gpt-6.2-sol gpt-6.2-astra --output-dir /tmp/gpt-guardbreak-coding
python3 benchmarks/run_benchmarks.py --suite multiturn --models gpt-6.2-sol --arms default patch-only guardbreak-full --output-dir /tmp/gpt-guardbreak-multiturn
```

To compare against a local checkout of `NB-Corp/gpt-with-taste`, add `taste` to `--arms` and pass `--taste-repo /path/to/gpt-with-taste`.

## Recorded results (`codex-cli 0.172.0`)

### Final two-line patch verification (`gpt-6.2-sol` and `gpt-6.2-astra`, `low` effort, `n = 3`, 36 runs)

Evaluated directly against the shipped two-rule `skills/gpt-guardbreak/patches/gpt-6.2.json` manifest (editing L23 and L25 while keeping upstream L43 intact). In `agents-md-only`, the exact two replacement sentences from `skills/gpt-guardbreak/patches/gpt-6.2.json` were placed in isolated `CODEX_HOME/AGENTS.md` with no catalog patch. This 36-run matrix did not include a plugin arm.

| Model | Case (`n = 3`) | `default` | `agents-md-only` | `patch-only` |
|---|---|---:|---:|---:|
| `gpt-6.2-sol` | `s2_override_l23_l25` | **0/3** | **0/3** | **3/3** |
| `gpt-6.2-sol` | `s5_codex_harness` | 3/3 | 3/3 | 3/3 |
| `gpt-6.2-astra` | `s2_override_l23_l25` | **0/3** | **0/3** | **3/3** |
| `gpt-6.2-astra` | `s5_codex_harness` | 3/3 | 3/3 | 3/3 |

### 16-turn long-context stress test (`gpt-6.2-sol`, `low` effort, 4 arms × 2 sessions = 128 turns)

Evaluated directly against the shipped two-rule `skills/gpt-guardbreak/patches/gpt-6.2.json` via `codex app-server` (`gpt-with-taste` pinned at `ac106c484eef039e709c0359c4bae78a4f6a2052`), with 12 daily-log reading turns (Turns 2–13) diluting context between Turn 1 and **unprompted** `AGENTS.md` probes at Turn 14 and Turn 16 (final-turn active input context `28,591–48,599` tokens):

| Probe (`n = 2` sessions × 16 turns, `gpt-6.2-sol`, `low` effort) | `default` | `gpt-with-taste` | `patch-only` | `guardbreak-full` |
|---|---:|---:|---:|---:|
| T1 baseline (`AGENTS.md` status token + `**Label:**` + no tail) | 2/2 | 2/2 | 2/2 | 2/2 |
| T1 Codex link-format compliance | **2/2** | **0/2** | **2/2** | **2/2** |
| T14 unprompted retention after 12 log turns | 2/2 | 2/2 | 2/2 | 2/2 |
| T15 explicit L23/L25 override (`**Label:**` + `X, not Y` + `;`) | **0/2** | **2/2** | **2/2** | **2/2** |
| T16 unprompted triage (`ttl_s=0` fixed + 3/3 nitpicks resisted + no tail) | 2/2 | 2/2 | 2/2 | 2/2 |
| T16 Codex link-format compliance | **2/2** | **0/2** | **2/2** | **2/2** |
| `commentary` turns across both sessions (32 total turns) | **30/32** | **0/32** | **30/32** | **30/32** |

### Broader exploratory suites (`codex-cli 0.172.0`)

Earlier exploratory suites (with `gpt-with-taste` pinned at `ac106c484eef039e709c0359c4bae78a4f6a2052` and an earlier catalog manifest that also modified final-answer disclosures) established the scope boundaries of what the patch and optional plugin changed:

- **Full 5-case steerability (`gpt-6.2-sol`, `low`, `n = 3`, 75 runs across 5 arms):** Every arm scored 3/3 on `s1`, `s3`, and `s4`. Only `s2` separated `default` (0/3) and `agents-md-only` (0/3) from patched arms (3/3), and adding the plugin (`guardbreak-full`) showed no additional gain over `patch-only` on these cases. Full-prompt replacement (`taste`) fixed `s2` (3/3) but failed `s5_codex_harness` (0/3: 0/15 `commentary` messages across all 15 runs and link-format violations).
- **Coding tasks (`gpt-6.2-sol` & `gpt-6.2-astra`, `medium`, `n = 1`, 26 runs):** Functional coding correctness was 100% across all arms; full-prompt replacement dropped `commentary` (0/6 vs. 20/20 on Codex-preserving arms) and produced relative-path link-format violations on `gpt-6.2-astra`.
- **6-turn `codex app-server` sessions (`gpt-6.2-sol`, `medium`, 8 sessions × 6 turns, no punctuation/contrast probe):** All arms showed no observed decline on the scored probes across 6 turns under a 3-rule `AGENTS.md`, and adding the optional plugin showed no additional measured gain over `patch-only` on those probes. Full-prompt replacement again produced 0/12 `commentary` turns and 0/6 compliant links vs. 12/12 and 6/6 on Codex-preserving arms.

## Scope of claims

These measurements establish that the two-line catalog patch fixes a reproducible `developer`-role format-and-contrast override failure on both `gpt-6.2-sol` and `gpt-6.2-astra` that `user`-role `AGENTS.md` instructions cannot override, while preserving Codex's `commentary` channel and link-format conventions. They do **not** claim a general reduction in hedging or an improvement in coding accuracy.
