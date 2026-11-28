# ai-helpers public run, 28 Nov 2026

HELPERS: OK ollama:qwen2.5-coder:7b 19.5 s

| Step | Result |
|---|---|
| 1 Public check | **FAIL** (email hits; no real keys) |
| 2 Actions check | **PASS**, run from the PR 18 branch, not main |
| 3 Hardening | **PASS** (not yet run on Actions) |
| 4 Secrets presence | **FAIL** (one required secret missing, one not working) |
| 5 Discord path | **PASS** consistency; registration **NOT RUN** |
| 6 Central loop plan | **PASS** |
| 7 Priorities line | **PASS** |

QUEUE.md, docs/ and reports/ did not exist on main, so no step had been done before. No PR was merged and no default branch was pushed.

## 1. Public check: FAIL

- `gh api repos/ethanryan28-cmd/ai-helpers --jq .private` -> `false`
- Scanned `git log -p --all` and all git objects, PR refs included (42 refs, 47 commits at scan time). Matches were masked.
- Real keys (Groq, OpenRouter, GitHub, Google, Cerebras, Discord bot token and webhook, Anthropic, OpenAI, Shopify, Stripe, AWS, private key): **0**
- Prefix-only matches: 18 in the log, 47 in objects. All are guard patterns or docs.
- Phone matches: 2 and 6, all the placeholder in selftest.py. Street or suburb: 0.
- Email matches: 115 in the log. A personal address is in commit author or committer metadata (41 fields across all refs, including 17 commits on main). The rest are noreply or example addresses. **This fails the 0-hit gate.**
- No history rewrite: it is destructive and is Ethan's decision. Commits made in this run use the noreply address.
- Actions: 12 runs. 6 produced logs: 0 keys, only noreply emails. The other 6 ran no steps. 0 artifacts, 0 caches.
- PR text and comments: no keys or personal data. 0 forks, issues or releases.

Also public (not counted by the gate):

- Discord user ID in worker/wrangler.toml; Discord app ID in discord-register.yml.
- A third party's first name and a client reference in some code and docs.
- Private repo names in code and docs. NEEDS-ETHAN.md item 3 lists the repo names given in the task.
- Repo settings: workflow token defaults to write, Actions may approve pull requests, main is not protected.

## 2. Actions check: PASS (branch run)

- main's digest.py copies private task text, PR titles and NEEDS-CLAUDE lines into the public `claude/digests` branch. Dispatching main was unsafe.
- Fix: https://github.com/ethanryan28-cmd/ai-helpers/pull/18 (counts and statuses only). Offline leak test: 27 planted markers in output before, 0 after; 0 in the model prompt.
- Dispatched with `--ref claude/digest-privacy-2026-11-28`: success, https://github.com/ethanryan28-cmd/ai-helpers/actions/runs/46116167606
- Only annotation: Node 20 deprecation. No spending-limit or payment text.
- Earlier the same day the scheduled run failed with the billing annotation: https://github.com/ethanryan28-cmd/ai-helpers/actions/runs/46102438258
- The published digest was clean. All 5 target repos showed "FAIL (no report found)" although the reports exist (read with a different login). So `DIGEST_TOKEN` appears unable to read them (inferred).
- The daily schedule is still on. main should not leak while the token cannot read; **merge PR 18 before fixing the token.**

## 3. Hardening: PASS

- https://github.com/ethanryan28-cmd/ai-helpers/pull/19, label `automerge-ok`. main has no automerge workflow, so the label merges nothing today.
- `yaml.safe_load` on all 3 workflows: PASS. No `pull_request_target`, no fork-reachable trigger, permissions declared, concurrency set, every timeout 10 minutes or less.
- paths-ignore: not applicable, no push or pull_request triggers.
- Fixed a leak: ai-task printed the task text and the reply token in logs. Offline run of the new step printed only the mask command.

## 4. Secrets presence (names only): FAIL

- Present: `DIGEST_TOKEN`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `OLLAMA_API_KEY`, `OPENROUTER_API_KEY`
- Required and missing: `DISCORD_BOT_TOKEN`
- Present but apparently not working: `DIGEST_TOKEN` (see step 2)
- Optional and missing: `CEREBRAS_API_KEY`

## 5. Discord path

- Worker dispatches `ai-task.yml` on ref `main`; inputs task, mode, app_id and token match; mode choices auto, draft, build match; register script and worker agree on the `ai` command. `node --check`: OK.
- `discord-register.yml` not dispatched: no bot token.
- Worker not deployed or touched by this run. Deployment is unconfirmed. A local deploy attempt made outside this run (17:39 AEDT) stopped at step 1: `worker/wrangler.toml` missing, because that checkout was on a branch without the worker folder.
- Minor: the worker ignores the dispatch response, so a failed dispatch leaves Discord showing "thinking".

## 6. Central loop plan: PASS

- https://github.com/ethanryan28-cmd/ai-helpers/pull/20, label `docs` (label created in this run). docs/CENTRAL-LOOP.md only, no code.
- Facts checked against loop.py on main. The free checker disagreed on 2 points (time limit, test isolation); both changed.
- Main finding: cleaning environment variables does not protect the token from target-repo code. The plan says not to enable the runner until that code runs in a job with no secrets.

## 7. Priorities line: PASS

- hoko-collectables, branch `claude/automation-setup-2026-11-10`, commit `2db8754`: LOOP.md +2 lines. PRIORITIES.md exists on that branch. Default branch untouched.

## NOT CHECKED

- PR 18 and PR 19 on main. PR 19 has not run on Actions at all.
- actionlint (not used; YAML load only).
- ai-task.yml end to end, discord-register.yml, the Cloudflare worker, anything inside Discord.
- `DIGEST_TOKEN` scope (inferred from behaviour). Whether any secret value is valid, beyond what the runs show.
- Whether anyone copied the repo, and GitHub-side cached or unreachable objects.
- PR 17 already conflicts with main and edits two of the files PR 19 changes. Not resolved.

## NEEDS-ETHAN

Full clicks are in [NEEDS-ETHAN.md](../NEEDS-ETHAN.md).

1. Turn on email privacy.
2. Merge PR 18 (before item 3).
3. Replace `DIGEST_TOKEN`.
4. Merge PR 19.
5. Add `DISCORD_BOT_TOKEN`, run discord-register.
6. Deploy the Discord worker.
7. Lock down Actions settings (recommended).
8. Protect main (recommended).
9. Central runner decisions in PR 20.
10. Decide on a history rewrite for the email address.
11. `CEREBRAS_API_KEY` (optional).

HELPERS: calls 8, PASS 7, FAIL 1 (one Ollama attempt, retried on another provider), cost $0. 3 calls went to Codex on the ChatGPT login, no per-call charge. Both second-model reviews (plan, report) returned DISAGREE; the supported points were applied. 1 call was an accidental `ai --help`. The plan was helper-drafted and rewritten after fact-checking; NEEDS-ETHAN.md and this report were written by Claude (secrets and security content).

## COMPLETE
