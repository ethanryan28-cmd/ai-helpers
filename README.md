# ai-helpers

`ask.py` - free-model draft/check helper (Groq draft, Groq check with OpenRouter :free fallback). Stdlib only.

    python ask.py --role draft --task task.txt --out draft.txt
    python ask.py --role check --task draft.txt --out check.json

- draft: Groq (`openai/gpt-oss-120b`, falling back to other Groq chat models).
- check: Groq first, using a chat model from a different vendor than the draft model (Qwen preferred).
  Only if every Groq check model fails, or `GROQ_API_KEY` is missing, does it fall back to OpenRouter
  `:free` models (pricing 0 only). Paid models are never called.

Needs env GROQ_API_KEY (draft and check). OPENROUTER_API_KEY is only used for the check fallback. Never commit keys.
Exit codes: 0 ok, 2 blocked prompt, 3 hard fail or keys missing ("helper keys missing - do it yourself"), 4 bad args.
Cost must stay 0; every call is logged to `usage.log`.
Local Ollama fallback only with ASK_ALLOW_LOCAL=1.

Which work goes to helpers by default: see ROUTING.md (every repo CLAUDE.md points there).

## Free-model loop (21 Nov 2026)
- `router.py`: roles builder / drafter / checker, live model-list check with logged swaps (`diag/model-swaps.log`), chain Groq -> Cerebras (if keyed) -> OpenRouter :free -> Ollama (PC only). `ask.py` uses it (`--role draft|check|build`).
- `loop.py --repo <path>`: one loop run (QUEUE.md `[loop]` task -> Aider in a sandbox -> tests + checker -> PR). State and reports live on branch `claude/loop-reports` in each repo.
- `rollout.py`: adds `.github/workflows/free-loop.yml` + vendored `tools/ai-loop/` to a repo via PR.
- `digest.py` + `.github/workflows/daily-digest.yml`: daily digest to `diag/digest-YYYY-MM-DD.md` (branch `claude/digests`).
See `LOOP-BUILD-REPORT.md`.

## Ollama Cloud (21 Nov 2026)
- Provider `ollamacloud` in `router.py` (`https://ollama.com/v1`, catalog from `https://ollama.com/api/tags`), key from env/secret `OLLAMA_API_KEY`.
- Builder = Qwen Coder on Ollama Cloud, checker = DeepSeek on Ollama Cloud, drafter stays Groq (fastest). Without the key it is skipped and the old chain runs unchanged.
- Runs off the PC (Actions), so the loop no longer needs the laptop for Qwen/DeepSeek.
- After merge: re-run `python rollout.py <repo> "<cron>" [node]` per repo so the vendored `tools/ai-loop/` and workflow pick up the provider and the `OLLAMA_API_KEY` secret.

## Commander setup (updated)

Codex is the default commander (28 Dec 2026). Claude Code is the final checker and backup commander.
Codex handles coding via the `run_codex` MCP tool.
Qwen handles copy headlessly via `qwen -p`.
Groq and Ollama provide backup.
Claude Code checks all outputs.

## Discord + auto-seed (28 Nov 2026)
- `/ai task:<text> [mode]` in Discord -> Cloudflare Worker (`worker/`, free tier, locked to Ethan's user ID) -> `ai-task.yml` -> `discord_task.py` runs the free-model chain (build for code-ish, draft otherwise, different-vendor check) and posts the answer back via the interaction followup. No bot token on the runtime path.
- Setup (hands-only, once): see PR description. `discord-register.yml` registers the command from secret `DISCORD_BOT_TOKEN`.
- `loop.py` auto-seed: when QUEUE.md has no usable `[loop]` task, the drafter proposes ONE docs/tests task (same hard limits, never repeats, at most once per ~20h per repo). Disable with env `LOOP_NO_SEED=1`. Re-run `rollout.py` per repo to vendor the new loop.py.

## Poe (29 Dec 2026)
- Provider `poe` in `router.py` (`https://api.poe.com/v1`, OpenAI-compatible), key from env `POE_API_KEY` (Windows User env on the PC, or a repo/Actions secret). No key = skipped, nothing changes.
- Poe has no zero-price models: each call spends points from the key owner's Poe balance. So it sits LAST in the cloud chain (after Groq, Gemini, Cerebras, OpenRouter :free) and before local Ollama.
- Guards: balance must be >= `POE_MIN_POINTS` (100), at most `POE_DAILY_CALLS` (25) calls per 24 h, only text models priced under `POE_MAX_PROMPT` / `POE_MAX_COMPLETION` per token (cheapest first; Opus/Pro/image bots excluded). A 402 (out of points) skips Poe for the run. It never buys points: keep Poe's add-on points auto top-up OFF.
- Skipped in `ROUTER_LOCAL_ONLY=1`, `ROUTER_FREE_CLOUD_ONLY=1`, or `ROUTER_DISABLE_POE=1`.
- Usage log rows show `provider: poe`, `cost: 0`, `note: poe-points` (points, not dollars).
- Tests (offline, no key): `python -m unittest test_poe -v`.
- Note: the Claude cloud sandbox can't reach api.poe.com, so Poe works on the PC and in GitHub Actions, not inside Claude cloud runs.
