# CLAUDE.md (ai-helpers)


## Model routing (Ethan 28 Nov 2026, lean-mods on)
1. **Draft:** Groq or local Qwen (`qwen3:8b` on Ollama) writes the first draft: `python ~/ai-helpers/ask.py --role draft --task <brief> --out <draft>`.
2. **Check:** a second free model, not the one that drafted, checks it: `python ~/ai-helpers/ask.py --role check --task <draft> --out <verdict>` (OpenRouter `:free` DeepSeek/Qwen or the Gemini free tier).
3. **Sonnet** reviews only (a) drafts the check flagged FAIL or WARN and (b) anything touching money, pricing, orders or listings, whatever the check said.
4. **Fable** is for risky calls only: payments, auth, DB/migrations, security, trade/scoring logic, irreversible store writes. If Fable isn't available, use Sonnet.
5. Never send to a free model: keys, secrets, customer or client personal data, or pricing decisions. If a helper is down (exit 2/3), Claude does the work and notes `helpers skipped: <reason>`. Full table: ROUTING.md in ethanryan28-cmd/ai-helpers.
6. Free models only. No paid Ollama Cloud, no Copilot. Lean-mods stays on in every run.


For local-only work set ROUTER_LOCAL_ONLY=1. A local check is a self-check unless independent review is established. Do not treat it as a second opinion.
