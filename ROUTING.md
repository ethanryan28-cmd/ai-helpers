# ROUTING.md - which AI does what (updated 21 Nov 2026)

Free models do the bulk work; Claude directs, checks and applies. Every repo's CLAUDE.md points here.

## Default routing
| Work | Goes to | Fallback |
|---|---|---|
| Captions, rewording, summaries | gemma3:4b (local Ollama) | Groq gpt-oss-20b |
| Code drafts and bulk edits | Groq (gpt-oss-120b / qwen) | qwen2.5-coder:7b (local) |
| Reasoning drafts | deepseek-r1:8b (local) | Groq gpt-oss-120b |
| Checking routine output | Claude Sonnet | - |
| Big or risky calls (money, security, architecture) | Claude Opus / Fable only | - |

Measured 21 Nov 2026 on this PC (CPU only): gemma3:4b 2.7 tok/s, qwen2.5-coder:7b 1.4, deepseek-r1:8b 1.4, with 18-65 s cold load. Local is a fallback and for private text, not for speed. Groq answers in about 1-4 s, so use it first for anything non-private.
OpenRouter :free has a daily cap (free-models-per-day); do not depend on it.

## Start of run: smoke test
`python ~/ai-helpers/ask.py --role draft --task t.txt --out o.txt` with a one-word task. Put ONE line at the top of the report: `HELPERS: OK <model> <latency>` or `HELPERS: DOWN exit <n>` (name missing keys, never values). If DOWN, carry on yourself.

## Exit codes
0 ok - 2 blocked prompt, do it yourself - 3 no free model or keys missing, do it yourself - 4 bad args.

## Report it
Each run report: `HELPER CALLS: n - models - cost $X`. X must be 0.
## Never send to a helper
- Trade/scoring logic (OmniRotate, carry-bot), payments/Stripe, auth, `db/`, `supabase/`, migrations
- Client data (clearsky-seo content, Symbasis client material)
- Customer personal data: names, emails, phones, addresses, order numbers — strip them first
- `.env`, keys, tokens, passwords, anything with credentials
- Pricing decisions (helpers may draft copy, never set a price)

These stay Claude-only. ask.py's guard exits 2 on obvious secrets; that is a backstop, not the rule.

## Exit codes (detail)
0 ok · 2 blocked prompt → do it yourself · 3 no free model / keys missing → do it yourself, note `helpers skipped: exit 3` · 4 bad args → fix the call.

## Reporting (detail)
Each run report gets: `HELPER CALLS: n · models · cost $X` (X from usage.log; must be 0 — a non-zero cost is a FAIL).
