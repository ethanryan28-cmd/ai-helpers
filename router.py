#!/usr/bin/env python3
"""router.py - role -> model router with a fallback chain. Stdlib only. Keys from env only, never printed.

Roles: builder, drafter, checker.  Each role has a WANTED primary model (provider, id).
Every id is checked against the provider's LIVE model list first; if it is gone, the closest free
equivalent is swapped in and the swap is appended to diag/model-swaps.log.

Chain on 429 / timeout / empty reply / any HTTP or network error:
  role primary -> Groq -> Ollama Cloud (only if OLLAMA_API_KEY set; runs off the PC, incl. Actions)
               -> Cerebras (only if CEREBRAS_API_KEY set, else skipped and logged)
               -> OpenRouter (:free only, pricing 0)
               -> Poe (only if POE_API_KEY set; spends Poe points already in the account, never buys any;
                       cheap models only, balance floor + daily call cap, see POE below)
               -> Ollama local (PC runs only).
Paid models are never called. Cost > 0 is a hard fail (exit 3).

  from router import complete, aider_model
  provider, model, text = complete("drafter", system, user)
  aider_model("builder")   # -> litellm model string + env for aider
"""
import json, os, re, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DIAG = os.path.join(HERE, "diag")
LOG = os.path.join(HERE, "usage.log")
SWAPLOG = os.path.join(DIAG, "model-swaps.log")
URLS = {"groq": "https://api.groq.com/openai/v1", "cerebras": "https://api.cerebras.ai/v1",
        "openrouter": "https://openrouter.ai/api/v1", "ollamacloud": "https://ollama.com/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
        "poe": "https://api.poe.com/v1"}
KEYNAMES = {"groq": "GROQ_API_KEY", "cerebras": "CEREBRAS_API_KEY", "openrouter": "OPENROUTER_API_KEY",
            "ollamacloud": "OLLAMA_API_KEY", "gemini": "GEMINI_API_KEY", "poe": "POE_API_KEY"}
OLLAMA_CLOUD_TAGS = "https://ollama.com/api/tags"  # live catalog; direct cloud ids need no pull
OLLAMA = "http://localhost:11434"
NOT_CHAT = re.compile(r"whisper|orpheus|guard|tts|embed|vision-preview|safeguard|allam", re.I)

# What Ethan asked for -> what we try first. WANTED ids are checked against live lists.
# 21 Nov 2026: Ethan wants Qwen doing most of the work -> Qwen Coder on Ollama Cloud builds, DeepSeek checks.
# If OLLAMA_API_KEY is not set, candidates() skips ollamacloud and the old chain (OpenRouter/Groq) carries on as before.
WANTED = {
    "builder": ("gemini", "gemini-flash"),  # 21 Nov: Ollama Cloud is paid now; Gemini free tier builds, Groq etc. fall back
    "drafter": ("groq", "qwen/qwen3-32b"),
    "checker": ("gemini", "gemini-flash"),  # 2 Dec 2026: Ollama Cloud is paid -> checker moved to Gemini free tier
}
# Substitution preference (regexes, in order) when the wanted id is no longer live.
SUBS = {
    "builder": {"gemini": [r"gemini-[\d.]+-flash(?!-lite)", r"flash"],
                "ollamacloud": [r"qwen3-coder", r"qwen.*coder|coder", r"qwen", r"gpt-oss:120b"],
                "openrouter": [r"coder|code", r"nemotron-3-ultra", r"nemotron", r"gemma-4-31b", r"gemma"],
                "groq": [r"gpt-oss-120b", r"qwen"], "cerebras": [r"gpt-oss-120b", r"qwen", r"llama"]},
    "drafter": {"gemini": [r"flash-lite", r"flash"],
                "ollamacloud": [r"qwen3(?!-coder)", r"gpt-oss:120b", r"gpt-oss"],
                "groq": [r"qwen", r"gpt-oss-120b", r"gpt-oss-20b"], "cerebras": [r"qwen", r"gpt-oss-120b", r"llama"],
                "openrouter": [r"gemma-4-31b", r"nemotron-3-ultra", r"gemma", r"nemotron"]},
    "checker": {"gemini": [r"gemini-[\d.]+-flash(?!-lite)", r"flash"],
                "ollamacloud": [r"deepseek", r"kimi", r"gpt-oss:120b"],
                "openrouter": [r"deepseek", r"reasoning", r"nemotron-3-ultra", r"nemotron", r"gemma-4-31b"],
                "groq": [r"qwen", r"gpt-oss-120b", r"gpt-oss-20b"], "cerebras": [r"qwen", r"gpt-oss-120b", r"llama"]},
}
# Poe (29 Dec 2026): cheap models only, cheapest first. A different vendor from the drafter is
# picked for the checker automatically (exclude_vendor matches Poe's owned_by).
SUBS["builder"]["poe"] = [r"claude-haiku", r"gemini-[\d.]+-flash(?!-lite)", r"gpt-[\d.]+-mini", r"qwen"]
SUBS["drafter"]["poe"] = [r"qwen[\d.]+-flash", r"gemini-[\d.]+-flash-lite", r"claude-haiku", r"gpt-[\d.]+-nano"]
SUBS["checker"]["poe"] = [r"claude-haiku", r"gemini-[\d.]+-flash", r"gpt-[\d.]+-mini", r"qwen"]
OLLAMA_MODELS = {"builder": ["qwen2.5-coder:7b", "huihui_ai/deepseek-r1-abliterated:8b"],
                 "drafter": ["qwen2.5-coder:7b", "huihui_ai/deepseek-r1-abliterated:8b"],
                 "checker": ["huihui_ai/deepseek-r1-abliterated:8b", "qwen2.5-coder:7b"]}
CHAIN = ["groq", "gemini", "cerebras", "openrouter", "ollama"]
# Ollama Cloud needs paid credits (Ethan 21 Nov 2026) - opt-in only.
if os.environ.get("ROUTER_ENABLE_OLLAMACLOUD") == "1":
    CHAIN.insert(-1, "ollamacloud")

# ---- POE (Ethan 29 Dec 2026: "we should setup poe in the system") ----------------------------
# Poe's API is OpenAI-compatible (https://creator.poe.com/docs/external-applications/openai-compatible-api).
# It has no zero-price models: every call spends points from the key owner's Poe balance (free accounts
# get a small daily allowance, paid plans more). So Poe is the LAST cloud step, after every free provider,
# and only runs when ALL of these hold:
#   - POE_API_KEY is set (no key = skipped, nothing changes)
#   - ROUTER_DISABLE_POE, ROUTER_LOCAL_ONLY and ROUTER_FREE_CLOUD_ONLY are not "1"
#   - the live balance (GET /usage/current_balance) is at least POE_MIN_POINTS (default 100)
#   - fewer than POE_DAILY_CALLS (default 25) Poe calls in the last 24 h of usage.log
#   - the model's listed per-token price is under POE_MAX_PROMPT / POE_MAX_COMPLETION (cheap models only)
# It never buys points. A 402 (out of points) skips Poe for the rest of the process.
POE_BALANCE = "https://api.poe.com/usage/current_balance"
POE_ON = os.environ.get("ROUTER_DISABLE_POE") != "1" and os.environ.get("ROUTER_LOCAL_ONLY") != "1" \
    and os.environ.get("ROUTER_FREE_CLOUD_ONLY") != "1"
if POE_ON:
    CHAIN.insert(CHAIN.index("ollama"), "poe")


def _envnum(name, default):
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return float(default)


class HttpFail(Exception):
    def __init__(self, status, retry_after=None, daily=False):
        super().__init__(f"HTTP {status}")
        self.status, self.retry_after, self.daily = status, retry_after, daily


def getkey(name):
    """Windows User env (registry) first so stale terminals work; ROUTER_PROCESS_ENV_ONLY=1 / ASK_PROCESS_ENV_ONLY=1 skips it."""
    if os.environ.get("ROUTER_PROCESS_ENV_ONLY") != "1" and os.environ.get("ASK_PROCESS_ENV_ONLY") != "1":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                v = winreg.QueryValueEx(k, name)[0]
                if v:
                    return str(v).strip()
        except Exception:
            pass
    return os.environ.get(name, "").strip()


def http(url, key=None, body=None, timeout=120):
    h = {"Content-Type": "application/json", "User-Agent": "router.py/1.0"}
    if key:
        h["Authorization"] = "Bearer " + key
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=h, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        ra = None
        try:
            ra = float(e.headers.get("Retry-After", ""))
        except (TypeError, ValueError):
            pass
        daily = False
        try:
            daily = "per-day" in e.read().decode("utf-8", "replace")[:500]
        except Exception:
            pass
        raise HttpFail(e.code, ra, daily) from None


def note(msg):
    sys.stderr.write(f"[router] {msg}\n")


def swap_log(line):
    try:
        os.makedirs(DIAG, exist_ok=True)
        with open(SWAPLOG, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {line}\n")
    except OSError:
        pass


def usage_log(role, provider, model, t0, u, cost, nt=""):
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "role": role, "provider": provider,
           "model": model, "latency_s": round(time.time() - t0, 2),
           "prompt_tokens": u.get("prompt_tokens", 0), "completion_tokens": u.get("completion_tokens", 0),
           "total_tokens": u.get("total_tokens", 0), "cost": cost, "note": nt}
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass
    if cost and cost > 0:
        note(f"COST > 0 ({cost}) - STOP. Hard fail.")
        sys.exit(3)


_LIVE = {}
_POE_VENDOR = {}  # poe model id -> owned_by, filled by live_models
_DEAD = set()  # providers that answered 402 (no paid credits) - skipped for the rest of the process; never pay


def _mark_dead(prov, e):
    if isinstance(e, HttpFail) and e.status == 402 and prov not in _DEAD:
        _DEAD.add(prov)
        swap_log(f"{prov} returned 402 (needs paid credits) - skipped for this run")
        note(f"{prov} needs paid credits (402) - skipping it")


def live_models(provider, key):
    """Live chat-capable model ids (OpenRouter: :free with pricing 0 only). Cached per process; [] on failure."""
    if provider in _LIVE:
        return _LIVE[provider]
    try:
        if provider == "ollamacloud":
            data = [{"id": m.get("model") or m.get("name")} for m in http(OLLAMA_CLOUD_TAGS, key).get("models", [])]
        else:
            data = http(URLS[provider] + "/models", key)["data"]
    except Exception as e:
        note(f"{provider} model list failed: {type(e).__name__}")
        _LIVE[provider] = []
        return []
    out = []
    for m in data:
        mid = m["id"].removeprefix("models/")
        if NOT_CHAT.search(mid):
            continue
        if provider == "poe":
            if not _poe_cheap(m):
                continue
            _POE_VENDOR[mid] = str(m.get("owned_by") or "")
            out.append(mid)
            continue
        if provider == "openrouter":
            p = m.get("pricing") or {}
            free = all(float(p.get(k, 0) or 0) == 0 for k in ("prompt", "completion", "request"))
            mods = (m.get("architecture") or {}).get("output_modalities") or ["text"]
            if not mid.endswith(":free") or not free or mid.startswith("openrouter/") or "text" not in mods:
                continue
        out.append(mid)
    if provider == "poe":  # cheapest first
        price = {m["id"]: _poe_price(m) for m in data}
        out.sort(key=lambda mid: price.get(mid, 1))
    _LIVE[provider] = out
    return out


def _poe_price(m):
    p = m.get("pricing") or {}
    try:
        return float(p.get("prompt")) + float(p.get("completion"))
    except (TypeError, ValueError):
        return 1.0


def _poe_cheap(m):
    """Text chat model with a listed per-token price under the caps. Null/request pricing is skipped
    (on Poe null means request-priced, not free). Image/video/audio bots are skipped."""
    p = m.get("pricing") or {}
    try:
        pp, cp = float(p.get("prompt")), float(p.get("completion"))
    except (TypeError, ValueError):
        return False
    if re.search(r"image|video|banana|veo|seedance|imagine|tts|audio|omni|sora|flux|runway|kling", m.get("id", ""), re.I):
        return False
    return pp <= _envnum("POE_MAX_PROMPT", 0.000001) and cp <= _envnum("POE_MAX_COMPLETION", 0.000005)


_POE_OK = None  # cached gate result for this process


def poe_gate(key):
    """True when Poe may be used now: balance >= POE_MIN_POINTS and under the 24 h call cap. Never prints the key."""
    global _POE_OK
    if _POE_OK is not None:
        return _POE_OK
    _POE_OK = False
    cap = int(_envnum("POE_DAILY_CALLS", 25))
    since = time.time() - 86400
    used = 0
    try:
        with open(LOG, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                    if rec.get("provider") == "poe" and \
                            datetime.fromisoformat(rec["ts"]).timestamp() >= since:
                        used += 1
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass
    if used >= cap:
        note(f"poe skipped: {used} calls in 24 h (cap POE_DAILY_CALLS={cap})")
        swap_log(f"poe SKIPPED: daily cap {cap} reached")
        return False
    try:
        bal = int(http(POE_BALANCE, key, timeout=20).get("current_point_balance", 0))
    except Exception as e:
        note(f"poe skipped: balance check failed ({type(e).__name__} {getattr(e, 'status', '')})")
        return False
    floor = int(_envnum("POE_MIN_POINTS", 100))
    if bal < floor:
        note(f"poe skipped: balance {bal} under POE_MIN_POINTS={floor}")
        swap_log(f"poe SKIPPED: balance {bal} < {floor}")
        return False
    note(f"poe ok: balance {bal}, {used}/{cap} calls in 24 h")
    _POE_OK = True
    return True


def resolve(role, provider, wanted, live):
    """wanted id if live, else closest substitute (logged), else None."""
    if wanted in live:
        return wanted
    for rx in SUBS[role].get(provider, []):
        for m in live:
            if re.search(rx, m, re.I):
                swap_log(f"role={role} provider={provider} wanted={wanted} GONE -> swapped to {m}")
                note(f"{role}: {provider}/{wanted} is gone; using {m}")
                return m
    return None


def candidates(role, exclude_vendor=None):
    """Ordered [(provider, model)] for a role, honouring the chain and logging skips/swaps."""
    wp, wid = WANTED[role]
    order = [wp] + [p for p in CHAIN if p != wp]
    out, seen = [], set()
    for prov in order:
        if prov == "ollama":
            if os.environ.get("GITHUB_ACTIONS") or os.environ.get("ASK_ALLOW_LOCAL") == "0" \
                    or os.environ.get("ROUTER_ALLOW_LOCAL") == "0":
                continue
            for m in OLLAMA_MODELS[role]:
                out.append(("ollama", m))
            continue
        key = getkey(KEYNAMES[prov])
        if not key:
            if prov in ("cerebras", "ollamacloud", "gemini", "poe"):
                swap_log(f"role={role} {prov} SKIPPED: {KEYNAMES[prov]} not set")
                note(f"{prov} skipped: {KEYNAMES[prov]} not set")
            continue
        if prov == "poe" and not poe_gate(key):
            continue
        live = live_models(prov, key)
        if not live:
            continue
        want = wid if prov == wp else None
        picks = []
        first = resolve(role, prov, want, live) if want else None
        if first:
            picks.append(first)
        for rx in SUBS[role].get(prov, []):
            for m in live:
                if re.search(rx, m, re.I) and m not in picks:
                    picks.append(m)
        if prov == "openrouter":  # a couple of other free models as last resort
            picks += [m for m in live if m not in picks][:2]
        for m in picks[:3]:
            vend = _POE_VENDOR.get(m, m.split("-")[0]) if prov == "poe" else m.split("/")[0]
            if exclude_vendor and vend.lower() == exclude_vendor.lower() and len(picks) > 1:
                continue
            if (prov, m) not in seen:
                seen.add((prov, m))
                out.append((prov, m))
    return out


def _chat(provider, model, system, user, max_tokens, role, timeout):
    t0 = time.time()
    if provider == "ollama":
        r = http(OLLAMA + "/api/chat", None, {"model": model, "stream": False, "options": {"temperature": 0.2},
                 "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, timeout=600)
        text = (r.get("message", {}).get("content") or "")
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
        if not text:
            raise RuntimeError("empty local reply")
        n = r.get("prompt_eval_count", 0), r.get("eval_count", 0)
        usage_log(role, "ollama-local", model, t0, {"prompt_tokens": n[0], "completion_tokens": n[1], "total_tokens": sum(n)}, 0)
        return text
    key = getkey(KEYNAMES[provider])
    body = {"model": model, "temperature": 0.2, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    r = http(URLS[provider] + "/chat/completions", key, body, timeout=timeout)
    text = (r["choices"][0]["message"].get("content") or "").strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    if not text:
        raise RuntimeError("empty reply")
    u = r.get("usage") or {}
    if provider == "poe":  # Poe bills points from the existing balance; dollars are never charged here
        usage_log(role, provider, model, t0, u, 0, "poe-points")
        return text
    usage_log(role, provider, model, t0, u, float(u.get("cost", 0) or 0))
    return text


def complete(role, system, user, max_tokens=2048, timeout=90, exclude_vendor=None, parse=None, max_models=8):
    """Walk the chain until a model answers (and `parse(text)` succeeds, if given).
    Returns (provider, model, text_or_parsed). Raises RuntimeError when every step failed."""
    last = None
    cands = candidates(role, exclude_vendor)
    tried = 0
    for prov, model in cands:
        if prov in _DEAD:
            continue
        if tried >= max_models:
            break
        tried += 1
        try:
            text = _chat(prov, model, system, user, max_tokens, role, timeout if prov != "ollama" else 600)
            return prov, model, (parse(text) if parse else text)
        except SystemExit:
            raise
        except HttpFail as e:
            last = e
            note(f"{prov}/{model} failed: HTTP {e.status}")
            _mark_dead(prov, e)
            if e.status == 429 and e.retry_after and e.retry_after <= 3:
                time.sleep(e.retry_after)
        except Exception as e:
            last = e
            note(f"{prov}/{model} failed: {type(e).__name__}")
    raise RuntimeError(f"router: every model failed for role={role} ({type(last).__name__ if last else 'no candidates'})")


def aider_model(role="builder"):
    """Pick the first candidate that answers a 1-token ping; return (litellm_model, env_additions, provider, model)."""
    for prov, model in candidates(role):
        if prov in _DEAD:
            continue
        try:
            _chat(prov, model, "Reply OK.", "OK", 400, role + "-ping", 60)
        except SystemExit:
            raise
        except Exception as e:
            note(f"aider ping {prov}/{model} failed: {type(e).__name__} {getattr(e, 'status', '')}")
            _mark_dead(prov, e)
            continue
        if prov == "ollama":
            return "ollama_chat/" + model, {"OLLAMA_API_BASE": OLLAMA}, prov, model
        key = getkey(KEYNAMES[prov])
        if prov in ("ollamacloud", "gemini", "poe"):  # OpenAI-compatible endpoints
            return "openai/" + model, {"OPENAI_API_KEY": key, "OPENAI_API_BASE": URLS[prov]}, prov, model
        env = {KEYNAMES[prov]: key}
        pref = {"groq": "groq/", "cerebras": "cerebras/", "openrouter": "openrouter/"}[prov]
        return pref + model, env, prov, model
    raise RuntimeError(f"router: no model answered for aider role={role}")


if __name__ == "__main__":
    role = sys.argv[1] if len(sys.argv) > 1 else "drafter"
    for c in candidates(role):
        print(role, *c)
