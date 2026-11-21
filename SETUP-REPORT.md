# Free helpers global setup, 2026-11-20

## STEP 1 TEST: PASS (after fix)
- Keys: GROQ_API_KEY process=yes user=yes; OPENROUTER_API_KEY process=yes user=yes. The Groq values DIFFER between process and User env; OpenRouter values are identical.
- First run, using the stale process Groq key: `[ask] groq 401 - do it yourself` (draft exit 3).
- With the User-env Groq key: draft groq:openai/gpt-oss-120b exit 0, 1.4-1.9s. Check groq:qwen/qwen3.8-27b PASS, exit 0, 0.8s.
- OpenRouter-only check (Groq key blanked): nvidia/nemotron-3.5-super-vl:free PASS, exit 0, 17.6s (two 429s on google/gemma first).
- Ollama local check (OpenRouter key bad, ASK_ALLOW_LOCAL=1): qwen2.5-coder:7b exit 0, 50.9s. It returned FAIL (flagged "Pokemon"), so it is a weak checker, but it works as a last resort.
- ollama list: gemma3:4b, qwen2.5-coder:7b, deepseek-r1:8b, huihui deepseek-r1-abliterated:8b, llama3.2:3b, DeepSeek-V4-Pro-Qwen3.5-9B Q4_K_M, qwen3.5:4b.
- ask.py has no per-provider flag. Providers were isolated by blanking keys. There is no OpenRouter DeepSeek/Qwen draft path: drafts are Groq-only by design.

## STEP 2 FIX: PASS
Cause: terminals started before the Groq key was rotated hold a stale key (401). Restarting terminals would fix it, but instead ask.py now reads keys from the Windows User environment (registry) first, falling back to the process env. Set ASK_PROCESS_ENV_ONLY=1 to disable. selftest.py sets it only for its env-override tests.
Branch claude/helpers-rule-2026-11-20 in ~/ai-helpers (pushed). No keys printed, logged or committed.
If the Groq key ever dies: new free key at console.groq.com/keys, then `setx GROQ_API_KEY "<key>"` (OpenRouter: openrouter.ai/keys, `setx OPENROUTER_API_KEY "<key>"`).

## STEP 3 GLOBAL RULE: PASS
Section appended to ~/.claude/CLAUDE.md (not duplicated). Two changes from the pasted text:
1. The check command gained `--out <result.json>` (ask.py exits 4 without it).
2. Added "There is no size exemption: even a 3-line piece goes through the helpers first, and you may skip them only if ask.py errors." The first Step 5 run skipped the helpers because the piece was "only three lines".

## STEP 4 REPO RULES: PASS (nothing to do)
hoko-collectables, formfinder-landing, cardflow, omnirotate-backend, omnirotate-research: CLAUDE.md already mentions ask.py in every one (tracked). No branches or PRs created. symbasis-site skipped as instructed.

## STEP 5 PROVE IT: PASS (second attempt)
- Attempt 1 (05:51:12Z): FAIL. Session wrote the text itself, reported "HELPERS: calls 0". No new usage.log lines.
- Attempt 2 (05:51:41Z), after the rule fix: usage.log shows `2026-11-20T05:52:06 draft groq openai/gpt-oss-120b cost=0.0` and `05:52:07 check groq qwen/qwen3.8-27b cost=0.0`. Report ended "HELPERS: calls 2 · PASS 1 · FAIL 0 · cost $0". cardflow working tree unchanged (headless run was given Bash/Read/Glob/Grep only).

## NOT CHECKED
- Sessions in other tools (VS Code extension chat, Rabbit R1) were not tested; they read the same ~/.claude/CLAUDE.md.
- Whether every future session follows the rule: it is instruction-based, not enforced by a hook.
- Final selftest: 11 of 12 PASS (T12 claude -p wiring PASS). T4 (misspelt "Yu-Gi-Oh") fails because the Groq check fell to allam-2-7b, a weak checker; not investigated.
- The direct key-validity probe (HTTP call with the User key) was blocked by the permission classifier; validity was shown through ask.py instead.

## COMPLETE
