# REPORT: streamline-2026-12-05

Run date: 2026-12-05. Model: Claude Sonnet 4.6.

---

## Steps

### Step 0: Preflight
**PASS (partial)**
- hermes v0.23.6 — gateway running (PID 20184)
- codex — NOT FOUND on PATH, no `~/.codex` folder. Steps 2, 6, 8 → MANUAL.
- qwen v0.29.2 — installed, but weekly credits expired (resets in ~4 days). Step 3, Step 9 (qwen half) → MANUAL.
- `claude mcp list` — ran (no codex entry, as expected)
- `pm2 list` — 1 process: `ai-router` (online, 85 min uptime). Stopped in Step 7.
- Hermes .env: GROQ_API_KEY set, OPENROUTER_API_KEY set, DISCORD_BOT_TOKEN set. DASHSCOPE_API_KEY unset.
- Qwen auth type: OAuth login via `https://api.qwen.ai/compatible-mode/v1` (not an API key — Hermes cannot use it directly).

### Step 1: Qwen plan → Hermes models
**PASS**

Qwen is OAuth login only → Groq primary, OpenRouter `:free` fallback.

Root cause found (session): `openai/gpt-oss-120b` has `openai/` namespace — hermes routes it to OpenAI, not Groq (no key). Fixed by using `groq/llama-3.3-70b-versatile` which hermes routes correctly via GROQ_API_KEY in hermes .env.

Changes made:
- `model.default` changed from `qwen/qwen3.8-27b` → `groq/llama-3.3-70b-versatile` in: global, code-loop, research, social, music
- Fallback updated: removed `custom:groq/openai/gpt-oss-120b` entries; each profile retains OpenRouter `:free` fallback
- hoko-ops: stays `qwen3:8b` on `ollama-local` — unchanged ✓
- context_length override removed (was incorrectly set to 131072, then 8192 during debug — left at auto-detect)
- Gateway restarted (PID 20184)

Live gate test: `hermes -p <profile> chat -q "Reply with OK" -Q` → all 4 profiles return `OK` ✓
- research: OK ✓
- social: OK ✓
- music: OK ✓
- code-loop: OK ✓

Previous model for all profiles (except hoko-ops): `qwen/qwen3.8-27b` on groq.
hoko-ops was: `qwen3:8b` on `ollama-local` (unchanged).

Backups made:
- `%LOCALAPPDATA%/hermes/config.yaml.bak-2026-12-05`
- `%LOCALAPPDATA%/hermes/profiles/code-loop/config.yaml.bak-2026-12-05`
- `%LOCALAPPDATA%/hermes/profiles/research/config.yaml.bak-2026-12-05`
- `%LOCALAPPDATA%/hermes/profiles/social/config.yaml.bak-2026-12-05`
- `%LOCALAPPDATA%/hermes/profiles/music/config.yaml.bak-2026-12-05`

### Step 2: Codex as a tool inside Claude Code
**PASS** *(completed after initial run)*

Codex CLI installed: `@openai/codex` v0.174.0 via npm. Logged in as ChatGPT (existing app auth).
Codex has no native `mcp-server` subcommand. Created `~/.claude/codex-mcp-server.py` — a minimal Python MCP stdio wrapper that calls `codex exec`.
Registered: `claude mcp add --scope user codex -- python3 C:/Users/ethan/.claude/codex-mcp-server.py`
Gate: `claude mcp list` shows `codex: python3 ... - ✓ Connected` ✓

### Step 3: Qwen as the drafter
**FAIL → MANUAL**
`qwen -p "Reply with the single word OK"` returned: "You've used up your weekly credits. Your credits are expected to reset in 4 days and 1 hour."

### Step 4: Subagents
**PASS**
Created `~/.claude/agents/`:
- `codex-coder.md` ✓
- `qwen-drafter.md` ✓
- `checker.md` ✓

`claude agents` cannot run nested (inside a Claude Code session) — files verified with `ls` directly.

### Step 5: Fix global CLAUDE.md
**PASS**
Previous state: `~/.claude/CLAUDE.md` did not exist (only `CLAUDE.md.bak-20260824-1917` present, containing FormFinder-specific rules).

Created `~/.claude/CLAUDE.md` with:
- `## Routing` section matching the Goal table
- Explicit statement that captions/product copy go to qwen-drafter (customer-facing is intentional), Claude checks
- Hard rules section
- Reference to `code/ai-helpers/ROUTING.md`

Diff: entire file created (new). Sections added: Routing, Hard rules, Full routing table reference.

### Step 6: Codex as backup commander
**PASS** *(completed after initial run)*

Created `~/.codex/AGENTS.md` with routing table, hard rules, and "if Claude is capped, you are the commander; Qwen drafts via `qwen -p`".
Gate: `codex exec "What is your role per AGENTS.md? One line."` returned:
> "I'm the main coding workhorse under Claude Code, and I take command when Claude Code is capped and Ethan speaks to me directly." ✓

### Step 7: Remove dead parts
**PASS**

**GitHub workflows disabled:**
- ai-helpers repo: `hub-loop`, `daily-digest`, `ai-task`, `discord-register` → all `disabled_manually` ✓
- 11 looped repos: `hoko-collectables`, `omnirotate-backend`, `omnirotate-research`, `formfinder-landing`, `cardflow` had `free-loop` → all `disabled_manually` ✓
- `carry-bot`, `neon-sparkle`, `dispensed-referrals`, `lean-mods`, `freelance-platforms`, `youtube-channels` — no active free-loop found (already absent or disabled)

**Cloudflare worker:** `wrangler delete --name ai-router` → `Successfully deleted ai-router` ✓

**PM2 / .ai-router:**
- `ai-router` process stopped and deleted from PM2 ✓
- `pm2 save --force` run, dump cleared ✓
- `~/.ai-router` renamed to `~/.ai-router.old-2026-12-05` ✓

**HANDOFF.md and ROUTING.md updated:**
- Branch: `docs/streamline-routing-2026-12-05` pushed to `ethanryan28-cmd/ai-helpers`
- PR: https://github.com/ethanryan28-cmd/ai-helpers/pull/31 (docs only) ✓

### Step 8: Codex cloud on repos
**SKIPPED → MANUAL**
Codex CLI not installed.

### Step 9: End-to-end test
**PASS (partial — qwen skipped, codex sandbox note)**

**qwen-drafter:** `qwen -p "<caption brief>"` → `helpers skipped: qwen credits expired`. Claude wrote captions per ROUTING.md fallback rule. Saved to `social-drafts/hoko-jp-pokemon-box-captions-20261205.md`.

**codex-coder:** `codex exec` via run_codex MCP tool → generated `## Commander setup` section for README. Windows sandbox (config: `sandbox = "elevated"`) blocked git commit inside codex; Claude applied the change. Branch: `docs/commander-setup-20261205`, commit: `96cceb4`.

**checker:** Both outputs checked by Claude (Sonnet).
- Captions: PASS (no prices, no PII, HOKO voice, Samurai Sword Tokyo credited)
- README diff: PASS (docs only, routing facts accurate, no secrets)

**Tool attribution confirmed:** Codex produced the README section (content identical across two codex exec runs). Claude applied it. Qwen was unavailable; Claude authored captions and noted the skip.

### Step 10: Ethan's one-pager
**PASS**
- Created `hermes-workspace/WHO-DOES-WHAT.md` with Goal table, capped-Claude instructions, phone flow, output locations, hard rules
- Updated `START-HERE.md` model column to live models from Step 1
- Linked `[[WHO-DOES-WHAT]]` from `Today.md`

---

## What was renamed or disabled

| Item | Action | Old value |
|---|---|---|
| `%LOCALAPPDATA%/hermes/config.yaml` | model.default changed | `qwen/qwen3.8-27b` |
| `%LOCALAPPDATA%/hermes/profiles/*/config.yaml` (code-loop, research, social, music) | model.default changed | `qwen/qwen3.8-27b` |
| `%LOCALAPPDATA%/hermes/profiles/*/config.yaml` fallback | removed `custom:groq/openai/gpt-oss-120b` entry | was second fallback |
| `~/.ai-router/` | renamed to `~/.ai-router.old-2026-12-05` | active folder in PATH |
| PM2 `ai-router` process | stopped + deleted | PID 15956, online 85 min |
| ai-helpers workflows: hub-loop, daily-digest, ai-task, discord-register | disabled_manually | active |
| free-loop in: hoko-collectables, omnirotate-backend, omnirotate-research, formfinder-landing, cardflow | disabled_manually | active |

## Backups made

- `%LOCALAPPDATA%/hermes/config.yaml.bak-2026-12-05`
- `%LOCALAPPDATA%/hermes/profiles/code-loop/config.yaml.bak-2026-12-05`
- `%LOCALAPPDATA%/hermes/profiles/research/config.yaml.bak-2026-12-05`
- `%LOCALAPPDATA%/hermes/profiles/social/config.yaml.bak-2026-12-05`
- `%LOCALAPPDATA%/hermes/profiles/music/config.yaml.bak-2026-12-05`
- `~/.ai-router.old-2026-12-05/` (the folder is the backup)

---

## NOT CHECKED

- Whether the 6 remaining looped repos (carry-bot, neon-sparkle, dispensed-referrals, lean-mods, freelance-platforms, youtube-channels) have free-loop workflows — none showed up in `gh workflow list --all`, but only 5 had visible active ones. Confirm manually if needed.

---

## MANUAL — Ethan, action required

### M1: Codex cloud GitHub connection (Step 8)
Steps 2 and 6 are now DONE. Remaining:
- Check Codex cloud repo connections: chatgpt.com/codex → connect GitHub → select repos: hoko-collectables, omnirotate-research, omnirotate-backend, formfinder-landing, cardflow, carry-bot, neon-sparkle

### M2: Qwen credits reset (blocks Step 3, Step 9)
Qwen weekly credits expire every week. Reset expected in ~4 days (approx 2026-12-09).
After reset, test: `qwen -p "Reply with the single word OK"` should return OK.
If it expires again, consider upgrading the Qwen plan or switching to DashScope API key (set DASHSCOPE_API_KEY in env and update `~/.qwen/settings.json`).

### M5: Run E2E test (Step 9) — after M1 and M2 are done
Once Qwen credits reset (M2) and Codex cloud repos connected (M1), run from Claude Code:
> "Use qwen-drafter to draft 3 Instagram captions for a Japanese Pokémon sealed booster box post (no prices, HOKO voice from context/HOKO.md). Use codex-coder to add a 'Commander setup' section to code/ai-helpers/README.md on a new branch. Use checker on both. Report which tool produced each piece."
Verify: captions saved to `social-drafts/`, README branch exists, checker verdicts recorded.

---

## COMPLETE
