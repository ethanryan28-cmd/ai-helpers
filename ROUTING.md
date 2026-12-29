# ROUTING.md — which AI does what (Ethan, updated 2026-12-28)

Goal: save Claude usage. Ethan starts jobs in Codex. Codex commands and does code, Qwen drafts copy, Groq/Ollama back them up. Claude is called only for the work in the "Claude only" row. If Codex is capped, Claude Code takes over as commander. Every repo's CLAUDE.md points here. Every Claude Code run follows it.

## 0. Who does what (this table wins if anything below disagrees)
| Work | Who | How |
|---|---|---|
| Plan, build, check, commit (default commander) | Codex | Ethan types the job in Codex |
| Claude only: Shopify and Klaviyo changes, pricing, orders, payments, auth, migrations, secrets, final check before anything goes live | Claude Code | Short, scoped request with the diff or file; no full-repo reads |
| Code, repo work, long jobs | Codex | `codex` MCP tool / `codex-coder` subagent (Windows PC). In cloud runs with no Codex: Claude does it. |
| Captions, copy, docs, research write-ups | Qwen on Groq | `qwen-draft.cmd -p "<brief>"` / `qwen-drafter` subagent (Windows PC) |
| Backup drafter / checker, and all cloud runs | Groq/OpenRouter free | `ask.py --role draft|check` (sections 1-5 below) |
| Private store/ops text | Local Ollama qwen3:8b | Hermes #hoko-ops |
| Phone remote | Hermes | Discord "Hermes HQ" |
| Last cloud backup when every free model is capped (opt-in) | Poe (`router.py` provider `poe`) | Only with `POE_API_KEY` set. Spends points already in Ethan's Poe account, never buys any. Cheap models only, balance floor 100 points, 25 calls a day. Same "never send" list as §3. Off with `ROUTER_DISABLE_POE=1`. |

On the PC use the Codex/Qwen route first and fall back to `ask.py` only if it fails. In cloud runs `ask.py` is the route.

**Removed 2026-12-05:** hub-loop workflow (0 successful runs 21 Nov–3 Dec), Discord `/ai` command (Cloudflare Worker → ai-task.yml), `.ai-router` local process. All disabled/renamed, not deleted.

## 1. Start of every run — smoke test
```
[ -d ~/ai-helpers ] || git clone --depth 1 https://github.com/ethanryan28-cmd/ai-helpers ~/ai-helpers
echo "Reply with the single word OK" > /tmp/t.txt
python ~/ai-helpers/ask.py --role draft --task /tmp/t.txt --out /tmp/o.txt; echo "exit $?"
```
Put ONE line at the top of the run report:
- `HELPERS: OK <model> <latency>` or
- `HELPERS: DOWN exit <n> — <first stderr line>`. If keys are missing, name which of GROQ_API_KEY / OPENROUTER_API_KEY is unset (names only, never values).

If DOWN, do everything yourself and carry on. The digest reports it.

## 2. Default routing for ask.py (cloud runs, or PC fallback)
| Work | Who drafts | Who checks | Claude does |
|---|---|---|---|
| Docs, READMEs, runbook text, report prose, PROPOSED specs, test-case lists | `ask.py --role draft` | `ask.py --role check` | review + apply |
| Draft-only repo markdown (profiles, episode scripts, gig copy) | draft | check | fact-check against the repo's facts file |
| Code items size S: tests, scripts, CI, lint/type fixes | draft (patch or file) | gate + check | apply, run gate, fix |
| Every PR diff ≤12k chars | — | `ask.py --role check` first | Claude review after; a FAIL is the FIX-retry input |
| HOKO social captions | draft | check | verify set names/prices against Shopify |
| HOKO set guides / blog drafts / SEO titles | draft (from Shopify + Urara sheet facts pasted in) | check | verify every fact, save draft |
| HOKO customer email replies (routine FAQ) | draft (question text only, see §3) | check | apply canon from CLAUDE.md, add names back, save Gmail draft |

Task files: item spec + only the excerpts needed, ≤12k chars.

## 3. Never send to a helper
- Trade/scoring logic (OmniRotate, carry-bot), payments/Stripe, auth, `db/`, `supabase/`, migrations
- Client data (clearsky-seo content, Symbasis client material)
- Customer personal data: names, emails, phones, addresses, order numbers — strip them first
- `.env`, keys, tokens, passwords, anything with credentials
- Pricing decisions (helpers may draft copy, never set a price)

These stay Claude-only. ask.py's guard exits 2 on obvious secrets; that is a backstop, not the rule.

## 4. Exit codes
0 ok · 2 blocked prompt → do it yourself · 3 no free model / keys missing → do it yourself, note `helpers skipped: exit 3` · 4 bad args → fix the call.

## 5. Report it
Each run report gets: `HELPER CALLS: n · models · cost $X` (X from usage.log; must be 0 — a non-zero cost is a FAIL).
