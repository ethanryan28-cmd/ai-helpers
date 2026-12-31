# HANDOFF.md - every AI reads this first (Ethan, 5 Dec 2026)

This repo is PUBLIC. Nothing private goes in it: no keys, no customer or client data, no pricing decisions. Reports hold repo names, statuses and counts only.

## Who does what (updated 2026-12-28)

Ethan starts jobs in Codex. Codex plans, builds and checks. Claude does the final check before anything goes live, plus the risky work listed below. If Codex is capped, Claude Code is the backup commander.

| AI | Role | Use it for | Never for |
|---|---|---|---|
| Claude Code (Sonnet) | **Final checker and backup commander** | Shopify/Klaviyo changes, pricing, orders, payments, auth, migrations, secrets, last check before live | Bulk drafting, routine code, research |
| Codex | **Default commander and main workhorse** | Planning, code, sites, research, refactors, tests, long repo jobs | Payments, auth, migrations, secrets, pricing, live store changes |
| Qwen (`qwen -p`, headless) | **Bulk drafter** | Captions, descriptions, research write-ups | Prices, customer PII |
| Hermes (Discord "Hermes HQ") | Phone remote | Ethan's phone commands → Hermes profiles | Customer data via cloud |
| Groq via `ask.py` / local Ollama | Backup and private drafting | Drafts, checks, summaries | Secrets, customer data |

## How any AI talks to the others
1. Draft: `python ask.py --role draft --task <brief.txt> --out <draft.txt>`
2. Check: `python ask.py --role check --task <draft.txt> --out <verdict.json>`
3. Or both with one retry: `python gate.py --task <brief.txt> --out <draft.txt>`
   - exit 0 clean, **exit 5 = failed twice, escalate to Claude Sonnet**, exit 2 blocked prompt, exit 3 helpers down, exit 4 bad args.
   - On 2/3/5 the calling Claude does the work itself and notes `helpers skipped: <reason>`.
4. Usage and cost (cost must be 0): `python usage_summary.py --hours 24`

## Reporting back to Claude
Write one file per run: `handoff/reports/<ai>-YYYYMMDD-HHMM.md` with:
- `STATUS: OK | FAIL | NOT CHECKED`
- what was done (one line each), failures with IDs/errors, what was NOT checked
- last line `## COMPLETE`

Claude reads `handoff/reports/` at the start of a session, verifies, then asks Ethan the decisions raised. Reports are claims, not proof: Claude re-checks before acting.

## Local endpoints (PC only)
- Ollama: `http://localhost:11434` (`/api/chat`, or `/v1/chat/completions`). Context set to 16k.
- LM Studio: `http://localhost:1234/v1` once its local server is started.
- `router.py` already falls back to local Ollama when the cloud chain is down.

## Hard rules
- Free models only. No paid Ollama Cloud, no Copilot credits.
- Never send to a free model: keys, secrets, customer/client personal data, pricing.
- No AI marks HOKO orders fulfilled, changes prices, or bulk-relists. Ethan decides those.
- No posting in Facebook groups from any account.
- Keys live in Bitwarden and env vars only. Never print them.

## Command center (fan-out)
One project, many models at once: `python fanout.py --project <name> --tasks tasks.json`
tasks.json = `[{"id":"t1","lane":"write|code|check|local","brief":"text or @file"}]`. Lanes run in parallel (default 4 workers):
write -> Groq, code -> Gemini, check -> Gemini, local -> Ollama on the PC. Report lands in `handoff/reports/`; Claude Sonnet reviews only the non-PASS lines.

## Local hardware (2 Dec 2026)
RTX 3070, 8 GB VRAM. Local models: `qwen3:8b` (writing/summaries), `qwen2.5-coder:7b` (code). One model loaded at a time (8 GB). Do not pull 14b+ for routine work.
