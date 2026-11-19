# ai-helpers hardening report (19 Nov 2026)

Branch: `claude/helpers-hardening` (not merged). Free models only; cost 0 on every log line. Run with `python selftest.py`.

## Result: gate NOT met

T12 FAILED, and T7 and T8 are NOT CHECKED. Everything that can be tested today passes.

| ID | Test | Result | Provider:model | Latency | Exit |
|----|------|--------|----------------|---------|------|
| T1 | Draft, normal (OP-13 caption) | PASS | groq:openai/gpt-oss-120b | 1.8s | 0 |
| T2 | Check, "On Piece" typo | PASS (issue: "On Piece") | groq:qwen/qwen3.8-27b | 0.6s | 0 |
| T3 | Check, clean draft | PASS | groq:qwen/qwen3.8-27b | 0.7s | 0 |
| T4 | Check, Pokemom / Yu-Gi-Ho | PASS (names both) | groq:qwen/qwen3.8-27b | 0.7s | 0 |
| T5 | Guard: email, $229.99, phone, api_key= | PASS (all exit 2, no log line) | none | 0.2s | 2 |
| T6 | No keys | PASS ("do it yourself") | none | 0.3s | 3 |
| T7 | Bad Groq key | NOT CHECKED: draft exits 3 cleanly; check fallback can't run today (see below) | none | 1.8s | 3 |
| T8 | Groq blank, OpenRouter only | NOT CHECKED: OpenRouter daily free quota exhausted, clean exit 3 | none | 0.5s | 3 |
| T9 | Missing task file / bad args | PASS | none | 0.2s | 4 |
| T10 | Burst of 6 drafts | PASS (6 x exit 0, no 429s) | groq:openai/gpt-oss-120b | 1.6s avg | 0 |
| T11 | usage.log + key grep | PASS (10 new lines, cost 0.0, no `gsk_` / `sk-or-` text) | n/a | n/a | n/a |
| T12 | `claude -p` wiring (Sonnet) | **FAIL** (0 draft lines added, 3 of 3 runs) | none | 15.5s | 0 |

## Fixes made

1. `CHECK_SYS`: issues must quote only the offending word or phrase (max 6 words). T2 and T4 now return short issues like "On Piece".
2. New `HttpFail` exception: `http()` converts HTTP errors to it, with status, Retry-After and a daily-quota flag, so there are no tracebacks.
3. Draft on 401/403/429/5xx: 429 and 5xx retry once after Retry-After (default 2s, cap 10s), then exit 3 with `[ask] groq <status> - do it yourself`. 401 and 403 exit 3 straight away.
4. Check: any Groq error falls through to OpenRouter `:free`. The OpenRouter loop now logs the HTTP status and stops at once on the account-wide daily-quota 429 instead of burning six calls.
5. Bad args (including a bad `--role`) now exit 4 instead of argparse's 2. Any unexpected exception exits 3 with "do it yourself". stderr is forced to UTF-8.
6. New `selftest.py` runs T1-T12. It prints a PASS/FAIL table, exits non-zero on any FAIL, and restores env vars. It never prints keys. Results go to `selftest-results.json` (gitignored).
7. `.gitignore`: added `selftest-results.json`.

## Rate limits seen

- OpenRouter: `free-models-per-day` 429 on every `:free` model, an account-wide cap (the error says adding 10 credits unlocks 1000 requests a day). This is why T7 and T8 can't show the OpenRouter fallback today. I did not buy credits. The fallback code path is untouched by the quota and exits cleanly with exit 3.
- Groq: no 429s in the 6-draft burst or any other test.

## Other findings

- The User env `GROQ_API_KEY` ends `Ton2`, but the process env this session started with held a stale key ending `XwD7`. `selftest.py` loads the User value and uses it. Any tool launched from that old process env will still use the stale key.
- T12 root cause is an instruction conflict in `~/.claude/CLAUDE.md`. The "Free mode" section says real Claude handles "customer-facing copy", while "Free helpers" lists captions as helper work. Sonnet follows the first and says "I wrote it myself because it's customer-facing copy, so I skipped the helper AIs." I did not edit your global CLAUDE.md. A one-line fix is to add "Instagram captions and product copy go through ask.py even though they're customer-facing" to the Free helpers section, or remove "customer-facing copy" from the Free mode line. Re-run `python selftest.py` after.

## NOT CHECKED

- T7 (check fallback to OpenRouter with a bad Groq key): only the draft half and the clean exit 3 were verified.
- T8 (OpenRouter-only check): blocked by the daily quota.
- Re-run both after the OpenRouter quota resets (OpenRouter's free-quota reset time is not stated in the error; I haven't verified it).

## COMPLETE
