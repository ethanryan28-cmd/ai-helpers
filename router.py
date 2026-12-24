#!/usr/bin/env python3
"""router.py - role -> model router with a fallback chain. Stdlib only. Keys from existing environment or Hermes settings in free-only worker mode, never printed.

Roles: builder, drafter, checker.  Each role has a WANTED primary model (provider, id).
Every id is checked against the provider's LIVE model list first; if it is gone, the closest free
equivalent is swapped in and the swap is appended to diag/model-swaps.log.

Chain on 429 / timeout / empty reply / any HTTP or network error:
  role primary -> Groq -> Ollama Cloud (only if OLLAMA_API_KEY set; runs off the PC, incl. Actions)
               -> Cerebras (only if CEREBRAS_API_KEY set, else skipped and logged)
               -> OpenRouter (:free only, pricing 0) -> Ollama local (PC runs only).
Paid models are never called. Cost > 0 is a hard fail (exit 3).

  from router import complete, aider_model
  provider, model, text = complete("drafter", system, user)
  aider_model("builder")   # -> litellm model string + env for aider
"""
import json, math, os, re, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DIAG = os.path.join(HERE, "diag")
LOG = os.path.join(HERE, "usage.log")
SWAPLOG = os.path.join(DIAG, "model-swaps.log")
URLS = {"groq": "https://api.groq.com/openai/v1", "cerebras": "https://api.cerebras.ai/v1",
        "openrouter": "https://openrouter.ai/api/v1", "ollamacloud": "https://ollama.com/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/openai"}
KEYNAMES = {"groq": "GROQ_API_KEY", "cerebras": "CEREBRAS_API_KEY", "openrouter": "OPENROUTER_API_KEY",
            "ollamacloud": "OLLAMA_API_KEY", "gemini": "GEMINI_API_KEY"}
OLLAMA_CLOUD_TAGS = "https://ollama.com/api/tags"  # live catalog; direct cloud ids need no pull
OLLAMA = "http://127.0.0.1:11434"
LOCAL_CONTEXT = 4096
LOCAL_OUTPUT = 1024
LOCAL_INPUT_BYTES = 6000  # conservative preflight, not an exact tokenizer
FORBIDDEN_MODEL = re.compile(r"qwen3[.]8[-:]27b", re.I)


def local_only():
    return os.environ.get("ROUTER_LOCAL_ONLY") == "1"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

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
                "groq": [r"gpt-oss-120b", r"qwen", r"gpt-oss-20b"], "cerebras": [r"gpt-oss-120b", r"qwen", r"llama"]},
    "drafter": {"gemini": [r"flash-lite", r"flash"],
                "ollamacloud": [r"qwen3(?!-coder)", r"gpt-oss:120b", r"gpt-oss"],
                "groq": [r"qwen", r"gpt-oss-120b", r"gpt-oss-20b"], "cerebras": [r"qwen", r"gpt-oss-120b", r"llama"],
                "openrouter": [r"gemma-4-31b", r"nemotron-3-ultra", r"gemma", r"nemotron"]},
    "checker": {"gemini": [r"gemini-[\d.]+-flash(?!-lite)", r"flash"],
                "ollamacloud": [r"deepseek", r"kimi", r"gpt-oss:120b"],
                "openrouter": [r"deepseek", r"reasoning", r"nemotron-3-ultra", r"nemotron", r"gemma-4-31b"],
                "groq": [r"qwen", r"gpt-oss-120b", r"gpt-oss-20b"], "cerebras": [r"qwen", r"gpt-oss-120b", r"llama"]},
}
OLLAMA_MODELS = {role: ["qwen3:8b"] for role in WANTED}
CHAIN = ["groq", "gemini", "cerebras", "openrouter", "ollama"]
# Ollama Cloud needs paid credits (Ethan 21 Nov 2026) - opt-in only.
if os.environ.get("ROUTER_ENABLE_OLLAMACLOUD") == "1":
    CHAIN.insert(-1, "ollamacloud")


class HttpFail(Exception):
    def __init__(self, status, retry_after=None, daily=False):
        super().__init__(f"HTTP {status}")
        self.status, self.retry_after, self.daily = status, retry_after, daily


def _hermes_key(name):
    """Read only the requested provider key in place, never export or copy settings.

    This fallback is limited to the existing Hermes worker's free-cloud mode.
    The settings file location matches the worker's existing Discord configuration.
    """
    if local_only() or os.environ.get("ROUTER_FREE_CLOUD_ONLY") != "1":
        return ""
    if name not in {"OPENROUTER_API_KEY", "GROQ_API_KEY"}:
        return ""
    if name == "GROQ_API_KEY" and os.environ.get("ROUTER_GROQ_FREE_CONFIRMED") != "1":
        return ""
    root = os.environ.get("LOCALAPPDATA")
    if not root:
        return ""
    try:
        with open(os.path.join(root, "hermes", ".env"), encoding="utf-8-sig") as f:
            for line in f:
                n, sep, v = line.strip().partition("=")
                if sep and n.strip() == name:
                    v = v.strip()
                    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                        v = v[1:-1]
                    return v if v and not any(c.isspace() for c in v) else ""
    except (OSError, UnicodeError):
        pass
    return ""


def getkey(name):
    """Existing user/process env first; then the exact existing Hermes settings file."""
    if local_only():
        return ""
    process_only = os.environ.get("ROUTER_PROCESS_ENV_ONLY") == "1" or os.environ.get("ASK_PROCESS_ENV_ONLY") == "1"
    if not process_only:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                v = winreg.QueryValueEx(k, name)[0]
                if v:
                    return str(v).strip()
        except Exception:
            pass
    return os.environ.get(name, "").strip() or ("" if process_only else _hermes_key(name))


def http(url, key=None, body=None, timeout=120):
    h = {"Content-Type": "application/json", "User-Agent": "router.py/1.0"}
    if key:
        h["Authorization"] = "Bearer " + key
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=h, method="POST" if data else "GET")
    try:
        is_local = url.startswith(OLLAMA + "/")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect()) if is_local else urllib.request.build_opener(NoRedirect())
        if local_only() and not is_local:
            raise RuntimeError("cloud requests forbidden in local-only mode")
        with opener.open(req, timeout=timeout) as r:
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
        if NOT_CHAT.search(mid) or FORBIDDEN_MODEL.search(mid):
            continue
        if provider == "openrouter":
            p = m.get("pricing") or {}
            try:
                free = all(k in p and p[k] is not None and float(p[k]) == 0 for k in ("prompt", "completion"))
                free = free and all(float(p.get(k, 0) or 0) == 0 for k in ("request", "image", "web_search", "internal_reasoning"))
            except (ValueError, TypeError):
                free = False
            mods = (m.get("architecture") or {}).get("output_modalities") or ["text"]
            if not mid.endswith(":free") or not free or mid.startswith("openrouter/") or "text" not in mods:
                continue
        out.append(mid)
    _LIVE[provider] = out
    return out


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
    if local_only():
        order = ["ollama"]
        note("cloud providers skipped: local-only mode")
    elif os.environ.get("ROUTER_FREE_CLOUD_ONLY") == "1":
        order = ["openrouter"]
        if os.environ.get("ROUTER_GROQ_FREE_CONFIRMED") == "1":
            order.append("groq")
        else:
            note("Groq skipped: free-tier billing not verified")
        note("only OpenRouter zero-price models and verified Groq free tier are eligible")
    out, seen = [], set()
    for prov in order:
        if prov == "ollama":
            if os.environ.get("GITHUB_ACTIONS") or os.environ.get("ASK_ALLOW_LOCAL") == "0" \
                    or os.environ.get("ROUTER_ALLOW_LOCAL") == "0":
                continue
            try:
                tags = http(OLLAMA + "/api/tags", timeout=4)["models"]
                installed = {t.get("name") or t.get("model") for t in tags
                             if not t.get("remote_host") and not t.get("remote_model")}
            except Exception:
                note("Local Ollama skipped: cannot read installed models")
                continue
            for m in OLLAMA_MODELS[role]:
                if m not in installed:
                    note(f"Local Ollama skipped: {m} unavailable locally")
                    continue
                out.append(("ollama", m))
            continue
        key = getkey(KEYNAMES[prov])
        if not key:
            if prov in KEYNAMES:
                swap_log(f"role={role} {prov} SKIPPED: {KEYNAMES[prov]} not set")
                note(f"{prov} skipped: {KEYNAMES[prov]} not set")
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
            if exclude_vendor and m.split("/")[0].lower() == exclude_vendor.lower():
                continue
            if (prov, m) not in seen:
                seen.add((prov, m))
                out.append((prov, m))
    return out


def _chat(provider, model, system, user, max_tokens, role, timeout, proof=None):
    t0 = time.time()
    if provider == "ollama":
        if model != "qwen3:8b":
            raise RuntimeError("unapproved local model")
        if len((system + user).encode("utf-8")) > LOCAL_INPUT_BYTES:
            raise RuntimeError("local input too large; split into smaller steps")
        r = http(OLLAMA + "/api/chat", None, {"model": model, "stream": False, "think": False,
                 "options": {"temperature": 0.2, "num_ctx": LOCAL_CONTEXT, "num_predict": min(max_tokens, LOCAL_OUTPUT)},
                 "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, timeout=600)
        if r.get("remote_host") or r.get("remote_model") or r.get("model") != model:
            raise RuntimeError("unexpected or remote Ollama model")
        if r.get("done_reason") == "length":
            raise RuntimeError("local output truncated; split into smaller steps")
        text = (r.get("message", {}).get("content") or "")
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
        if not text:
            raise RuntimeError("empty local reply")
        n = r.get("prompt_eval_count", 0), r.get("eval_count", 0)
        usage_log(role, "ollama-local", model, t0, {"prompt_tokens": n[0], "completion_tokens": n[1], "total_tokens": sum(n)}, 0)
        return text
    if local_only() or FORBIDDEN_MODEL.search(model):
        raise RuntimeError("cloud or oversized model forbidden")
    key = getkey(KEYNAMES[provider])
    body = {"model": model, "temperature": 0.2, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if provider == "openrouter":
        if not key or not model.endswith(":free") or model not in live_models(provider, key):
            raise RuntimeError("OpenRouter request refused: no confirmed zero-price :free model")
        # Filter at the provider as well as against the zero-price model catalog.
        # https://openrouter.ai/docs/guides/routing/provider-selection
        body["provider"] = {"max_price": {"prompt": 0, "completion": 0, "request": 0, "image": 0},
                            "allow_fallbacks": False}
    r = http(URLS[provider] + "/chat/completions", key, body, timeout=timeout)
    u = r.get("usage") or {}
    if provider == "openrouter":
        # Never mistake a missing usage.cost for zero. The provider response is the proof.
        try:
            raw_cost = u["cost"]
            if raw_cost is None or isinstance(raw_cost, bool):
                raise ValueError("missing cost")
            cost = float(raw_cost)
            if not math.isfinite(cost) or cost < 0:
                raise ValueError("invalid cost")
        except (KeyError, ValueError, TypeError, OverflowError):
            note("OpenRouter cost unverified; STOP. No zero-cost proof.")
            raise SystemExit(3) from None
        usage_log(role, provider, model, t0, u, cost, "provider-reported")
        if cost != 0:
            raise SystemExit(3)
        if proof is not None:
            proof.update(provider=provider, model=model, cost=cost,
                         cost_source="response.usage.cost")
            ident = r.get("id")
            if isinstance(ident, str) and re.fullmatch(r"gen-[A-Za-z0-9_-]{1,100}", ident):
                proof["generation_id"] = ident
    else:
        usage_log(role, provider, model, t0, u, float(u.get("cost", 0) or 0))
    text = (r["choices"][0]["message"].get("content") or "").strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    if not text:
        raise RuntimeError("empty reply")
    return text


def complete(role, system, user, max_tokens=2048, timeout=90, exclude_vendor=None, parse=None, max_models=8):
    """Walk the chain until a model answers (and `parse(text)` succeeds, if given).
    Returns (provider, model, text_or_parsed). Raises RuntimeError when every step failed."""
    last = None
    cands = candidates(role, exclude_vendor)
    # Reserve one attempt for the local fallback even if earlier providers
    # supply more candidates than max_models.
    local = [c for c in cands if c[0] == "ollama"]
    cloud = [c for c in cands if c[0] != "ollama"]
    cands = cloud[:max(0, max_models - len(local))] + local[:max_models]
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
        if prov in ("ollamacloud", "gemini"):  # OpenAI-compatible endpoints
            return "openai/" + model, {"OPENAI_API_KEY": key, "OPENAI_API_BASE": URLS[prov]}, prov, model
        env = {KEYNAMES[prov]: key}
        pref = {"groq": "groq/", "cerebras": "cerebras/", "openrouter": "openrouter/"}[prov]
        return pref + model, env, prov, model
    raise RuntimeError(f"router: no model answered for aider role={role}")


def prove_free_openrouter():
    """One real completion, only an exact zero-price :free model, no other AI.

    Credentials stay in the same existing local settings source. Output is
    structured proof only; never print a key or a raw provider response.
    """
    os.environ.update(ROUTER_LOCAL_ONLY="0", ROUTER_FREE_CLOUD_ONLY="1",
                      ROUTER_ALLOW_LOCAL="0", ROUTER_GROQ_FREE_CONFIRMED="0")
    candidates_free = candidates("builder")
    if not candidates_free or any(p != "openrouter" or not m.endswith(":free") for p, m in candidates_free):
        raise RuntimeError("no eligible OpenRouter free model; no completion sent")
    provider, model = candidates_free[0]
    proof = {}
    reply = _chat(provider, model, "Reply exactly OK.", "OK", 128, "free-proof", 90, proof=proof)
    if proof.get("cost_source") != "response.usage.cost" or proof.get("cost") != 0 or reply.strip() != "OK":
        raise RuntimeError("free proof failed: expected an OK reply and provider-reported cost 0")
    proof["result"] = "PASS"
    return proof


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--prove-free-openrouter":
        try:
            print(json.dumps(prove_free_openrouter()))
        except Exception as e:
            note("free proof failed: " + type(e).__name__)
            sys.exit(2)
        sys.exit(0)
    role = sys.argv[1] if len(sys.argv) > 1 else "drafter"
    for c in candidates(role):
        print(role, *c)
