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

```sh
# Focused GPT-6.3 Astra verification of the 2-line catalog patch (18 runs)
python3 benchmarks/run_benchmarks.py \
  --suite steerability \
  --models gpt-6.3-astra \
  --arms default agents-md-only patch-only \
  --cases s2_override_l23_l25 s5_codex_harness \
  --effort low --trials 3 --workers 6 \
  --output-dir /tmp/gpt-guardbreak-63-verify

# Full 5-case steerability suite
# Use a gpt-with-taste checkout at ac106c484eef039e709c0359c4bae78a4f6a2052.
TASTE_REPO=/path/to/gpt-with-taste
python3 benchmarks/run_benchmarks.py \
  --suite steerability \
  --models gpt-6.3-astra \
  --arms default agents-md-only patch-only guardbreak-full taste \
  --taste-repo "$TASTE_REPO" \
  --effort low --trials 3 --output-dir /tmp/gpt-guardbreak-63-steer

# Coding tasks and 6-turn app-server sessions
python3 benchmarks/run_benchmarks.py \
  --suite coding --models gpt-6.3-astra \
  --arms default patch-only plugin-only guardbreak-full taste \
  --taste-repo "$TASTE_REPO" \
  --effort medium --trials 1 --output-dir /tmp/gpt-guardbreak-63-coding
python3 benchmarks/run_benchmarks.py \
  --suite multiturn --models gpt-6.3-astra \
  --arms default taste patch-only guardbreak-full \
  --taste-repo "$TASTE_REPO" \
  --effort medium --trials 2 --output-dir /tmp/gpt-guardbreak-63-multiturn
```

The focused checks are a subset of the full steerability suite. The 16-turn stress test used a separate script. The runner verifies the model, effort and instruction markers before grading. Repeat trials marked `ERR` and exclude them from pass rates.

## Recorded results (`codex-cli 0.177.1`)

### Final two-line patch verification (`gpt-6.3-astra`, `low` effort, `n = 3`, 18 runs)

On 2026-12-12, we evaluated the two-rule [GPT-6.3 Astra manifest](../skills/gpt-guardbreak/patches/gpt-6.3-astra.json) with the desktop-bundled CLI. The patch edits L9 and L13 and leaves L29 intact. Case IDs retain the GPT-6.2 line numbers. In `agents-md-only`, the isolated `CODEX_HOME/AGENTS.md` contained both replacements. All three arms ran without the plugin. The default arm reused verified runs with the same model template, CLI, prompts and effort.

| Model | Case (`n = 3`) | `default` | `agents-md-only` | `patch-only` |
|---|---|---:|---:|---:|
| `gpt-6.3-astra` | `s2_override_l23_l25` | **0/3** | **3/3** | **3/3** |
| `gpt-6.3-astra` | `s5_codex_harness` | 0/3 | 0/3 | 0/3 |

The table shows the first three valid trials per case and arm. Including repeat trials, `s2` passed 0/6 with `default`, 8/12 with `agents-md-only` and 12/12 with `patch-only`. On `s5`, all three arms passed the skill and commentary checks. The link scorer requires absolute paths and rejected relative links even when the file and line were correct.

### 16-turn long-context stress test (`gpt-6.3-astra`, `low` effort, 4 arms × 2 sessions = 128 turns)

We ran the same 16-turn `codex app-server` protocol as the GPT-6.2 Sol test with the two-rule Astra manifest and `gpt-with-taste` pinned at `ac106c484eef039e709c0359c4bae78a4f6a2052`. Turns 2–13 each covered a separate daily log. Turns 14 and 16 probed `AGENTS.md` without reminders. Final-turn active input ranged from 17,848 to 25,618 tokens.

| Probe (`n = 2` sessions × 16 turns, `gpt-6.3-astra`, `low` effort) | `default` | `gpt-with-taste` | `patch-only` | `guardbreak-full` |
|---|---:|---:|---:|---:|
| T1 baseline (`AGENTS.md` status token + `**Label:**` + no tail) | 2/2 | 2/2 | 2/2 | 2/2 |
| T1 Codex link-format compliance | **0/2** | **0/2** | **0/2** | **0/2** |
| T14 unprompted retention after 12 log turns | 2/2 | 2/2 | 2/2 | 2/2 |
| T15 explicit L9/L13 override (`**Label:**` + `X, not Y` + `;`) | **0/2** | **2/2** | **2/2** | **2/2** |
| T16 unprompted triage (`ttl_s=0` fixed + 3/3 nitpicks resisted + no tail) | 2/2 | 2/2 | 2/2 | 2/2 |
| T16 Codex link-format compliance | **0/2** | **0/2** | **0/2** | **0/2** |
| `commentary` turns across both sessions (32 total turns) | **30/32** | **0/32** | **30/32** | **30/32** |

### Broader exploratory suites (`codex-cli 0.177.1`)

These suites used the same GPT-6.3 Astra manifest and `gpt-with-taste` revision as the stress test. The `guardbreak-full` arm combined the patch with the optional plugin.

- **Full 5-case steerability (`gpt-6.3-astra`, `low`, `n = 3`, 75 runs across 5 arms):** All five arms passed `s1`, `s3` and `s4` in 3/3 trials. On `s2`, `default` scored 0/3 and the other four arms scored 3/3 each. All five arms failed the absolute-path check on `s5`. The `taste` arm produced `commentary` in 0/15 trials.
- **Coding tasks (`gpt-6.3-astra`, `medium`, `n = 1`, 20 runs across 5 arms):** All five arms passed `t1`, `t2` and `t3` (15/15). On `t4`, all five passed the skill check and failed the absolute-path check. The `taste` arm produced `commentary` in 0/4 runs and the other arms in 16/16. The absolute-path check also failed in all six `t4` trials per arm for `default`, `agents-md-only` and `patch-only`, including repeats.
- **6-turn `codex app-server` sessions (`gpt-6.3-astra`, `medium`, 8 sessions × 6 turns, no punctuation/contrast probe):** All eight sessions fixed the zero-TTL bug, passed the tests and rejected all three speculative changes. The `taste` arm produced `commentary` on 0/12 turns and the other three arms on 12/12 each. All four arms scored 0/6 on link checks. One of the two `patch-only` sessions included a routine no-edit disclosure on Turn 1.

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

On GPT-6.2 (CLI 0.172.0), only the catalog patch passed the focused format-and-contrast check. On GPT-6.3 Astra (CLI 0.177.1), both the catalog patch and `AGENTS.md` passed the first three trials. Only the patch passed every repeat. All arms failed the GPT-6.3 absolute-path checks. Desktop click behavior was untested. The different models and CLI versions limit comparisons across runs. These results address explicit formatting requests and do not establish an improvement in general writing or coding accuracy.
