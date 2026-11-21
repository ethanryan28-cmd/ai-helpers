# Setup check 2026-11-21

Run unattended on Ethan's PC. No key values printed. HELPERS: calls 12 (selftest x2, probes) - PASS 10 - FAIL 2 - cost $0.

## Step results
| Step | Result |
|---|---|
| 0. Read QUEUE.md / git log / reports | PASS (no QUEUE.md in ai-helpers; ROUTING.md already existed, rewritten in step 4) |
| 1. Selftest + provider probes | PARTIAL: Groq PASS, Ollama PASS, OpenRouter FAIL (daily free cap), 2 selftest FAILs |
| 2. Ollama benchmark | PASS |
| 3. Loop check | PASS with 1 broken loop fixed (hoko-collectables watcher) |
| 4. ROUTING.md + CLAUDE.md Routing sections | PASS |
| 5. Gate rerun | PASS for the fixes; T12 still FAIL, T7/T8/T20 NOT CHECKED |

## 1. Providers
| Provider | Result | Latency | Model |
|---|---|---|---|
| Groq | PASS | 0.4-0.7 s | openai/gpt-oss-20b (selftest also gpt-oss-120b, qwen/qwen3.8-27b) |
| OpenRouter ("Claude Code helper" key, the only one in env) | FAIL | 0.1-0.4 s | google/gemma-4-26b-a4b-it:free, nvidia/nemotron-3.5-lightning:free |
| Ollama local | PASS | see step 2 | gemma3:4b, qwen2.5-coder:7b, deepseek-r1:8b |

OpenRouter exact error: `HTTP 429 Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day`. The key is valid (key info call works): free tier, usage 0, no credits. Two stale slugs in the old list also 404: `meta-llama/llama-3.3-70b-instruct:free`, `openai/gpt-oss-20b:free` ("unavailable for free"). Live free list today has 11 models.

Selftest, first run: T3 FAIL (check on a clean caption flagged "OP-13", a model flake); T12 FAIL. Second run: T3 PASS; T12 FAIL again.
- T12 `claude -p wiring`: "draft lines added=0". Claude run via `-p` did not call ask.py (38-51 s). Not fixed; needs a look at how the test prompts claude and whether CLAUDE.md routing is picked up from the test directory.
- T7 bad groq key, T8 openrouter only, T20 build fallback: NOT CHECKED (need OpenRouter free quota, which is exhausted).

## 2. Ollama (CPU only, one 150-token cap prompt each)
Installed: deepseek-r1:7b, gemma3:4b, qwen2.5-coder:7b, deepseek-r1:8b, huihui_ai/deepseek-r1-abliterated:8b, llama3.2:3b, hf.co/Jackrong/DeepSeek-V4-Pro-Qwen3.5-9B-MTP-GGUF:Q4_K_M, qwen3.5:4b.
| Model | tok/s | cold load |
|---|---|---|
| gemma3:4b | 2.7 | 17.6 s |
| qwen2.5-coder:7b | 1.4 | 65.1 s |
| deepseek-r1:8b | 1.4 | 27.4 s |
Very slow: local is fallback/private only.

## 3. Loops
| Repo | Workflows (all enabled) | Last run |
|---|---|---|
| ai-helpers | daily-digest | 21 Nov 08:51 UTC success (manual) |
| hoko-collectables | daily, free-loop, gemini, gitleaks, loop-watchdog, meta-ads, pc-jobs, reconcile, social-calendar, watcher | all success; watcher last scheduled run 21 Nov 00:48 UTC FAILED (6 of last 8 failed) |
| formfinder-landing | CI, free-loop | success 21 Nov 08:46 UTC |
| omnirotate-backend | backup, bump-check, free-loop, gitleaks, health, keepalive, tests | all success |
| omnirotate-research | free-loop, Tests | success 21 Nov 08:46 UTC |
| symbasis-site | not checked (Brendan's repo, no local workflows) | NOT CHECKED |
| sideways-site | no GitHub remote, no workflows | n/a |

Repo secrets present: GROQ_API_KEY and OPENROUTER_API_KEY on ai-helpers, hoko-collectables, omnirotate-backend, omnirotate-research; hoko-collectables also GEMINI_API_KEY, FB_PAGE_ID, IG_BUSINESS_ID, META_PAGE_TOKEN. Not verified for formfinder-landing (secrets list not read). Missing everywhere: CEREBRAS_API_KEY (optional), DIGEST_TOKEN on ai-helpers (digest can only read its own repo; other repos show FAIL "no report found").

Fix made: hoko-collectables watcher failed with `Unknown JSON field: "authorAssociation"` because `gh issue list --json` has no such field. Changed to `gh api repos/$REPO/issues?...` and `author_association` (3 lines). Branch `claude/watcher-fix-20261121` (not merged, PR still to open). Test dispatch from that branch ran with no Unknown JSON error and "issues: []". Merge it to fix the scheduled run on main.

## 4. Routing
ROUTING.md rewritten in ai-helpers (routing table, measured speeds, kept the never-send-to-helper rules). "## Routing" section added to CLAUDE.md in ai-helpers (new file), hoko-collectables, formfinder-landing, omnirotate-backend, omnirotate-research, symbasis-site, sideways-site (new file). Committed on each repo's current claude/* branch and pushed, except:
- symbasis-site: committed locally only (Brendan's remote), branch claude/multi-ai-loop.
- sideways-site: committed locally, no remote.
- omnirotate-research: was on main; commit moved to claude/routing-20261121 (pushed); main untouched.
I wrote ROUTING.md directly rather than via `ai draft` (the brief dictated the content).

## Keys that need replacing / action
- OpenRouter key: valid but free daily cap hit. Add $10 credit or wait for reset to test fallbacks.
- "claude-cloud" OpenRouter key: not in the environment, NOT CHECKED.

## NOT CHECKED
T7, T8, T20 (OpenRouter quota); claude-cloud key; symbasis-site Actions; formfinder-landing secrets; the actual watcher fix on a real watch issue.

## COMPLETE