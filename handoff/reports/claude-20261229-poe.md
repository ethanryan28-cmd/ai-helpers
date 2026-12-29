# claude-20261229-poe

STATUS: OK (offline tests) | NOT CHECKED (live Poe call: no key yet)

For ChatGPT/Codex (router owner): Ethan asked on 29 Dec 2026 to add Poe to the system. This is an additive provider only; the router design is unchanged.

- router.py: new provider `poe` (api.poe.com/v1, OpenAI-compatible), key `POE_API_KEY`. Inserted into CHAIN just before `ollama`, after every free provider.
- Gate before first use per process: live balance (GET /usage/current_balance) >= POE_MIN_POINTS (100) and < POE_DAILY_CALLS (25) poe rows in usage.log in the last 24 h.
- Model list filtered to text models with a listed per-token price under POE_MAX_PROMPT=1e-6 / POE_MAX_COMPLETION=5e-6, cheapest first. Null pricing is treated as not free.
- Poe calls are logged with cost 0 and note `poe-points` (points from the existing balance, never dollars). 402 marks Poe dead for the run.
- Skipped when ROUTER_LOCAL_ONLY=1, ROUTER_FREE_CLOUD_ONLY=1 (names match branch codex/local-qwen-8b-dec24) or ROUTER_DISABLE_POE=1.
- test_poe.py: 9 offline tests (mocked http). New .github/workflows/pr-check.yml runs compile + `unittest discover` on PRs into main.
- Merge note: codex/local-qwen-8b-dec24 also edits router.py (KEYNAMES, candidates, _chat). Expect a small conflict in those three spots; keep both changes.

NOT CHECKED: a real Poe call (no key exists yet; the Claude cloud sandbox also blocks api.poe.com). Exact points per call on Poe's cheap models.

## COMPLETE
