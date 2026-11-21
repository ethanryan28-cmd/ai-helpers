# LOOP-BUILD-REPORT (21 Nov 2026)

HELPERS: calls 45 (Groq 20, OpenRouter :free 25) · cost $0 · I wrote this report and the code myself (the `ai` helper was not used for drafting).

**Read this first.** The loop is built and every repo runs green, but it does nothing until you put `- [ ] [loop] <task> (files: a.md, b.md)` lines in a repo's QUEUE.md. Every repo's QUEUE.md has no such lines (omnirotate-research's one test task is done), so scheduled runs will report "NO-TASK". Also, the daily digest reads nothing from Actions until you add `DIGEST_TOKEN` (see Hands-only).

## Step results

| Step | Result | Evidence |
|---|---|---|
| 0 Inventory | PASS | table below; every project has a remote or is flagged |
| 1 Router | PASS on the first full run, not reproducible later the same day | first run: 19 PASS / 1 NOT CHECKED (T12); T7 + T20 force a bad Groq key and got an answer via OpenRouter. Rerun later (OpenRouter free quota exhausted, every model 429): 15 PASS, 1 FAIL (T15), 4 NOT CHECKED (T7, T8, T12, T20). See the Step 1 note |
| 2 Loop runner | PASS | dry run on omnirotate-research made PR #12 and a report |
| 3 GitHub Actions | PASS (5 of 5 repos) | run URLs below, each checked with `gh run view` (every step green, report file on `claude/loop-reports`) |
| 4 Daily digest | PASS locally, partial in Actions | local run lists all 6 repos; the Actions run is green but shows NOT CHECKED for every repo until `DIGEST_TOKEN` is set |

### Step 0: inventory

| Project | Remote | Visibility | Default | Tests / lint |
|---|---|---|---|---|
| hoko-collectables | ethanryan28-cmd/hoko-collectables | private | main | Python `tests/test_*.py`; CI gitleaks |
| omnirotate-research | ethanryan28-cmd/omnirotate-research | private | main | `npm test`, `test:all`; CI `Tests` |
| omnirotate-backend | ethanryan28-cmd/omnirotate-backend | private | main | `npm test`; CI unit + gitleaks |
| formfinder-landing | ethanryan28-cmd/formfinder-landing | private | master | `next lint`, `next build`; CI `check` |
| cardflow | ethanryan28-cmd/cardflow | private | main | `next lint`, `next build`; CI |
| sideways-site | **NO REMOTE** | - | - | none |
| symbasis-site | brendanlam1/symbasis-site (Brendan's) | private | main | none |
| E:\claudecode\FormFinder | **NOT FOUND** (this PC has no E: drive) | - | - | - |
| ai-helpers | ethanryan28-cmd/ai-helpers | private | main | selftest.py |

### Step 1: router

`router.py` plus `ask.py` (now `--role draft|check|build`, same exit codes). Chain on 429, timeout, empty reply or any HTTP error: role primary → Groq → Cerebras (skipped and logged, no key) → OpenRouter `:free` → Ollama (PC runs only, never on Actions). `huihui_ai/deepseek-r1-abliterated:8b` and `qwen2.5-coder:7b` were already pulled.

Model swaps (IDs checked against the live provider lists):
- Builder `qwen/qwen3-coder:free`: gone → `nvidia/nemotron-3-ultra-550b-a55b:free`
- Drafter Groq `qwen/qwen3-32b`: gone → `qwen/qwen3.8-27b`
- Checker `deepseek/deepseek-r1-0528:free`: gone (only the paid version is listed) → `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`

Swaps are appended to `diag/model-swaps.log`. Selftest T7 changed on purpose: with a bad Groq key, draft now falls back and answers instead of exiting 3. T6 (no keys at all) still exits 3 with local fallback off.

**Step 1 note (added after a later rerun).** The bad-Groq-key fallback only works while OpenRouter's free quota has room (or a Cerebras key is set, or local Ollama is allowed). When OpenRouter returned 429 on every model, a bad Groq key made `ask.py` exit 3 cleanly ("do it yourself"), as designed, but with no answer. The selftest now marks T7/T8/T20 NOT CHECKED in that case instead of failing, and T8 no longer drifts to local Ollama. T15 (a good caption) failed on that rerun: the checker was the weaker Groq `gpt-oss-120b` stepping in for the 429'd OpenRouter model and invented an "unsupported claim". Earlier, T3/T18 had the same kind of false positive. Treat checker verdicts from fallback models as noisier; the Cerebras key (Hands-only 3) adds headroom.

### Step 2: loop runner

`loop.py`. Queue format: `- [ ] [loop] task (files: ...)`; only `[loop]` lines are picked. Per run: reads LEARNINGS.md + QUEUE.md, runs Aider with the builder model, runs tests and lint, has the checker review the diff, and only if both pass commits to `claude/loop-*` and opens a PR. Auto-merge only for docs/tests-only diffs on Ethan's own repos (code diffs stay as PRs). Two failures in a row → NEEDS-CLAUDE.md. State, LEARNINGS and reports live on branch `claude/loop-reports`, never on the default branch.
Hard limits in code: task-text and file-path deny lists (prices, discounts, listings, eBay, orders, tracking, payments, migrations, secrets, socials, email), never touches `.github/`, secret scan on the diff, max 8 files / 400 lines, never pushes the default branch. omnirotate repos: docs/tests files only. symbasis-site: local-only, no push.

Dry run on omnirotate-research: PR https://github.com/ethanryan28-cmd/omnirotate-research/pull/12 (README "Running the tests" section, tests PASS, checker PASS, merged as docs-only). Report on branch `claude/loop-reports`, `reports/loop-2026-11-21.md`.

### Step 3: GitHub Actions

Workflow `free-loop.yml` added by PR, merged, secrets set, dispatched:

| Repo | Workflow PR | Dispatch run | Result |
|---|---|---|---|
| hoko-collectables | https://github.com/ethanryan28-cmd/hoko-collectables/pull/63 | https://github.com/ethanryan28-cmd/hoko-collectables/actions/runs/44886228568 | success, NO-TASK report committed |
| omnirotate-research | https://github.com/ethanryan28-cmd/omnirotate-research/pull/13 | https://github.com/ethanryan28-cmd/omnirotate-research/actions/runs/44886440413 | success, report committed |
| omnirotate-backend | https://github.com/ethanryan28-cmd/omnirotate-backend/pull/35 | https://github.com/ethanryan28-cmd/omnirotate-backend/actions/runs/44886231539 | success, report committed |
| formfinder-landing | https://github.com/ethanryan28-cmd/formfinder-landing/pull/13 | https://github.com/ethanryan28-cmd/formfinder-landing/actions/runs/44886449389 | success, report committed |
| cardflow | https://github.com/ethanryan28-cmd/cardflow/pull/9 | https://github.com/ethanryan28-cmd/cardflow/actions/runs/44886457891 | success, report committed |
| symbasis-site | - | - | no workflow (Brendan's) |
| sideways-site | - | - | no remote |

(ai-helpers itself is not looped; it hosts the digest.) The ai-helpers code went in via PRs #3, #4 and #5.
`GROQ_API_KEY` and `OPENROUTER_API_KEY` were set from the PC on all 5 repos plus ai-helpers (never printed; the logs show `***`). `CEREBRAS_API_KEY` is not set on this PC, so it was skipped. I also turned on "Actions can create pull requests" for those repos.

**Minutes budget.** I could not read billing (the gh token lacks the `user` scope). From run history, the 6 repos used about 800 min in 21 days (hoko's count is capped at 300 runs, so the real figure is higher), which projects to about 1,200 a month. That leaves about 800 of the 2,000 free minutes. A 3-hour cron would cost about 240 runs per repo per month (about 1,200 min over 5 repos), so it does not fit. Chosen: every 12 hours, staggered (hoko 00:07/12:07 UTC, research 02:37/14:37, backend 04:07/16:07, formfinder 06:37/18:37, cardflow 08:07/20:07). An empty run costs about 1 billed minute (Aider and Node install only when a task exists): 5 × 60 = 300, digest 30, task runs allow about 100. Total about 430, leaving the account at about 1,650 of 2,000.

### Step 4: digest

`digest.py` plus `.github/workflows/daily-digest.yml` (21:23 UTC daily, writes to branch `claude/digests`). The table is built from data; the drafter writes a summary and the checker verifies it (the summary can still be loose, so the table is the source of truth). Local run: `diag/digest-2026-11-21.md` has a row for all 6 repos, the PRs opened, the NEEDS-CLAUDE items and the not-in-loop list. Actions run https://github.com/ethanryan28-cmd/ai-helpers/actions/runs/44886828314 is green and committed the file, but every repo shows NOT CHECKED because the Actions token cannot read other private repos.

## Things you should know

- **A privacy slip, now fixed.** Aider with `--yes-always` auto-added every file the model mentioned. In my manual debug run of omnirotate-research, about 40 source files went to OpenRouter's free provider, including trading and scoring code and `.env.example` (a template, no real keys), against ROUTING.md. The first loop run (08:33 UTC) likely did the same. `loop.py` now runs Aider in a throwaway sandbox that holds only the task's files, so this cannot recur. If those providers log or train on free-tier prompts, treat that source as exposed.
- OpenRouter's free models returned 429 several times; the chain fell through to Groq each time.
- `tools/ai-loop/loop.py` in the repos was vendored before my last two small fixes (stale NEEDS-CLAUDE cleanup). Re-run `python rollout.py <repo> "<cron>" [node]` to sync; this is cosmetic.

## NOT CHECKED
- Scheduled (cron) triggers: only `workflow_dispatch` was exercised.
- A run that actually builds something inside Actions: Aider install, `npm ci`, hoko pytest and PR creation with the Actions token were never exercised (no open tasks). Locally, PR creation worked.
- A code (non-docs) PR, and auto-merge refusing a code diff: never exercised.
- The Cerebras path (no key) and the Ollama fallback inside `loop.py`.
- symbasis-site local-only path: no run.
- Real Actions minutes (billing scope missing).
- T12 (`claude -p` wiring) was not run. T7/T8/T20 could not be re-confirmed on the later rerun (OpenRouter quota); they passed on the first run.
- `E:\claudecode\FormFinder`: could not be inventoried (no E: drive). Carl's PR-only rule is coded but untested.

## Hands-only items for Ethan
1. **Seed the loop.** In each repo's QUEUE.md add lines like `- [ ] [loop] Fix typos in README.md (files: README.md)`. Without them runs report NO-TASK.
2. **Digest token (needed for a useful daily digest).** Open https://github.com/settings/personal-access-tokens/new → Token name `ai-helpers-digest` → Repository access: Only select repositories → pick hoko-collectables, omnirotate-research, omnirotate-backend, formfinder-landing, cardflow → Permissions: Contents = Read-only, Pull requests = Read-only → Generate token → copy it. Then https://github.com/ethanryan28-cmd/ai-helpers/settings/secrets/actions/new → Name `DIGEST_TOKEN` → paste → Add secret.
3. **Cerebras free key (optional extra fallback).** Open https://cloud.cerebras.ai → sign up or log in → API Keys → Create new key → copy. In a terminal run `setx CEREBRAS_API_KEY "<key>"`, then for each repo `gh secret set CEREBRAS_API_KEY -R ethanryan28-cmd/<repo>` (hoko-collectables, omnirotate-research, omnirotate-backend, formfinder-landing, cardflow, ai-helpers) and paste when prompted.
4. **See real minute usage (optional).** Run `gh auth refresh -h github.com -s user`, approve in the browser, then open https://github.com/settings/billing/summary.
5. **sideways-site** has no remote. If you want it looped: https://github.com/new → private repo named sideways-site → then `git remote add origin <url>` and push from `~/sideways-site`. Tell me and I will roll it out.
6. **FormFinder.** `E:\claudecode\FormFinder` does not exist on this PC. Reconnect the E: drive, or tell me the path or GitHub remote.

## COMPLETE
