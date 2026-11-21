#!/usr/bin/env python3
"""ask.py - free-model draft/check helper.

  python ask.py --role draft --task task.txt --out draft.txt
  python ask.py --role check --task draft.txt --out check.json [--draft-model openai/gpt-oss-120b] [--brief task.txt]
  (--brief: strict mode; FAILs fragments, word-limit/required-element misses, banned phrases, invented facts)

draft -> Groq (openai/gpt-oss-120b; fallback: fastest other Groq chat model from /models)
check -> Groq first (a chat model from a different vendor than the draft model, Qwen preferred).
         Only if every Groq check model fails (or GROQ_API_KEY is missing) does it fall back to
         OpenRouter, ids ending ":free" only (pricing must be 0), different vendor than the
         draft model, DeepSeek/Qwen preferred; never openrouter/auto. If no :free model works,
         falls back to local Ollama qwen2.5-coder:7b. Paid models are never called.
Check output: {"verdict": "PASS|FAIL", "issues": [...]}
Text in/out only. Keys come from env only and are never printed.
Exit codes: 0 ok, 2 blocked prompt (sensitive), 3 hard fail (no free model, or keys missing), 4 bad args.
Local Ollama fallback only when ASK_ALLOW_LOCAL=1 (never in the cloud).
"""
import argparse, json, os, re, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "usage.log")
GROQ = "https://api.groq.com/openai/v1"
OR = "https://openrouter.ai/api/v1"
OLLAMA = "http://localhost:11434/api/chat"
LOCAL_MODEL = "qwen2.5-coder:7b"
GROQ_DRAFT = "openai/gpt-oss-120b"
# speed order for Groq fallback (smaller/faster first); must exist in live /models
GROQ_FAST = ["openai/gpt-oss-20b", "qwen/qwen3.8-27b", "openai/gpt-oss-safeguard-20b", "allam-2-7b"]
# check role on Groq: preferred order (different vendor than the draft model is enforced separately)
GROQ_CHECK = ["qwen/qwen3.8-27b", "allam-2-7b"]
GROQ_CHECK_TRIES = 3
NOT_CHAT = re.compile(r"whisper|orpheus|guard|tts|embed|vision-preview", re.I)
PREFER = [re.compile(p, re.I) for p in (r"^deepseek/", r"^qwen/", r"^google/", r"^nvidia/", r"^cohere/")]

# --- prompt hygiene: no credentials / customer data / pricing -------------------------------
BLOCK = [
    (re.compile(r"(gsk_|sk-or-|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{12,})"), "credential-like token"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "email address"),
    (re.compile(r"\b(?:password|passwd|api[_ -]?key|secret|bearer)\s*[:=]", re.I), "credential label"),
    (re.compile(r"(?:\$|AUD|A\$)\s?\d|\b\d+(?:\.\d{2})?\s?(?:AUD|dollars)\b", re.I), "pricing"),
    (re.compile(r"\b(?:\+?61|0)4\d{2}[ -]?\d{3}[ -]?\d{3}\b"), "phone number"),
]


def getkey(name):
    """Key from the Windows User env (registry) first, so stale terminals still work; else process env."""
    try:
        if os.environ.get("ASK_PROCESS_ENV_ONLY") == "1":
            raise OSError
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            v = winreg.QueryValueEx(k, name)[0]
            if v:
                return str(v).strip()
    except Exception:
        pass
    return os.environ.get(name, "").strip()


def guard(text):
    for rx, why in BLOCK:
        if rx.search(text):
            sys.stderr.write(f"[ask] BLOCKED: prompt contains {why}. Remove it; helpers never get that.\n")
            sys.exit(2)


# --- http ----------------------------------------------------------------------------------
class HttpFail(Exception):
    def __init__(self, status, retry_after=None):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.retry_after = retry_after
        self.daily = False  # set when the body says the account-wide daily free quota is gone


def http(url, key=None, body=None, timeout=120):
    h = {"Content-Type": "application/json", "User-Agent": "ask.py/1.0"}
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
        hf = HttpFail(e.code, ra)
        try:
            hf.daily = "per-day" in e.read().decode("utf-8", "replace")[:500]
        except Exception:
            pass
        raise hf from None


def log(role, model, provider, t0, usage, cost, note=""):
    rec = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "role": role, "provider": provider, "model": model,
        "latency_s": round(time.time() - t0, 2),
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "total_tokens": usage.get("total_tokens", 0),
        "cost": cost, "note": note,
    }
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    if cost and cost > 0:
        sys.stderr.write(f"[ask] COST > 0 ({cost}) - STOP. Hard fail.\n")
        sys.exit(3)


def chat_openai(base, key, model, system, user, provider, role, max_tokens=4000):
    t0 = time.time()
    body = {"model": model, "temperature": 0.2, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    r = http(base + "/chat/completions", key, body)
    text = (r["choices"][0]["message"].get("content") or "").strip()
    if not text:
        raise RuntimeError("empty reply")
    u = r.get("usage") or {}
    cost = float(u.get("cost", 0) or 0)
    log(role, model, provider, t0, u, cost)
    return text


def chat_local(system, user, role):
    t0 = time.time()
    r = http(OLLAMA, None, {"model": LOCAL_MODEL, "stream": False, "options": {"temperature": 0.2},
                            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
             timeout=600)
    text = (r.get("message", {}).get("content") or "").strip()
    if not text:
        raise RuntimeError("empty local reply")
    u = {"prompt_tokens": r.get("prompt_eval_count", 0), "completion_tokens": r.get("eval_count", 0)}
    u["total_tokens"] = u["prompt_tokens"] + u["completion_tokens"]
    log(role, LOCAL_MODEL, "ollama-local", t0, u, 0)
    return text


# --- model selection -----------------------------------------------------------------------
def groq_models(key):
    ids = [m["id"] for m in http(GROQ + "/models", key)["data"]]
    return [i for i in ids if not NOT_CHAT.search(i)]


def or_free_models(key, exclude_vendor):
    data = http(OR + "/models", key)["data"]
    out = []
    for m in data:
        mid = m["id"]
        p = m.get("pricing") or {}
        free = all(float(p.get(k, 0) or 0) == 0 for k in ("prompt", "completion", "request"))
        if not mid.endswith(":free") or not free or mid.startswith("openrouter/"):
            continue
        if mid.split("/")[0].lower() == exclude_vendor.lower():
            continue
        mods = (m.get("architecture") or {}).get("output_modalities") or ["text"]
        if "text" not in mods or "embed" in mid.lower():
            continue
        out.append(mid)

    def rank(mid):
        for i, rx in enumerate(PREFER):
            if rx.search(mid):
                return i
        return len(PREFER)
    return sorted(out, key=rank)


# --- roles ---------------------------------------------------------------------------------
DRAFT_SYS = ("You draft short routine copy for a trading-card shop (captions, descriptions, summaries, boilerplate). "
             "Use only facts given in the task. Do not invent prices, stock, dates or product details. "
             "Output only the draft text, no preamble.")
CHECK_SYS = ("You are a strict proofreader and fact-consistency checker for trading-card shop copy. "
             "Look for: misspelt or wrong product/franchise/set names (e.g. 'One Piece', 'OP-13', 'Pokemon', 'Yu-Gi-Oh'), "
             "typos, contradictions, invented claims, wrong language/edition claims. "
             "Reply with ONLY a JSON object: {\"verdict\": \"PASS\" or \"FAIL\", \"issues\": [\"...\"]}. "
             "FAIL if there is any issue. Each issue must quote ONLY the offending word or phrase (max 6 words), "
             "never the whole sentence, e.g. \"On Piece\". No markdown, no prose.")


CHECK_BRIEF_SYS = ("You are a STRICT editor and fact-checker for trading-card shop copy. You get the BRIEF that was given "
                   "to the writer and the DRAFT it produced. FAIL the draft if ANY of these is true: "
                   "(1) it is not made of complete sentences (a fragment such as 'A sealed Japanese booster box.' is a FAIL; "
                   "hashtags and a short call-to-action line are fine); "
                   "(2) it ignores a length or word limit, format, or any required element stated in the BRIEF; "
                   "(3) it uses a banned phrase or breaks a 'do not' rule in the BRIEF; "
                   "(4) it states a fact (product, set, language, stock, date, feature) that is not in the BRIEF; "
                   "(5) it has a misspelt product, franchise or set name, a typo, or a contradiction. "
                   "Reply with ONLY a JSON object: {\"verdict\": \"PASS\" or \"FAIL\", \"issues\": [\"...\"]}. "
                   "Each issue is short and quotes ONLY the offending phrase (max 6 words) plus the rule broken. No markdown, no prose.")

_MAXW = re.compile(r"(?:under|max(?:imum)?(?: of)?|at most|no more than|up to|within|limit(?: of)?|fewer than|less than|<=?)\s*(\d+)\s*words?"
                   r"|(\d+)\s*words?\s*(?:max(?:imum)?|or (?:less|fewer)|limit)", re.I)
_MINW = re.compile(r"(?:at least|min(?:imum)?(?: of)?|no fewer than|>=?)\s*(\d+)\s*words?", re.I)
_BAN_LINE = re.compile(r"(?:banned|forbidden|never use|do not use|don't use|must not (?:use|say|include)|avoid)[^:\n]*:\s*(.*)", re.I)


def brief_rules(brief):
    """Deterministic limits parsed from the brief: (max_words, min_words, [banned phrases])."""
    mx = [int(a or b) for a, b in _MAXW.findall(brief)]
    mn = [int(m) for m in _MINW.findall(brief)]
    banned = []
    for line in brief.splitlines():
        m = _BAN_LINE.search(line)
        if not m:
            continue
        quoted = re.findall(r"[\"'“‘]([^\"'”’]{3,60})[\"'”’]", line)
        if quoted:
            banned += quoted
        else:
            banned += [x.strip(" .") for x in re.split(r"[,;.]|\bor\b", m.group(1)) if 3 <= len(x.strip(" .")) <= 60]
    return (min(mx) if mx else None, max(mn) if mn else None, [b.lower() for b in banned])


def rule_issues(brief, draft):
    mx, mn, banned = brief_rules(brief)
    body = re.sub(r"#\w+", "", draft)
    n = len(draft.split())
    out = []
    if mx and n > mx:
        out.append(f"over word limit: {n} words, max {mx}")
    if mn and n < mn:
        out.append(f"under word minimum: {n} words, min {mn}")
    low = draft.lower()
    out += [f"banned phrase: {b}" for b in banned if b in low]
    sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", body) if x.strip()]
    if sents and not re.search(r"[.!?]['\")\]]*\s*$", body.strip()):
        out.append("last sentence has no end punctuation")
    return out


_PUNCT = {0x2010: "-", 0x2011: "-", 0x2012: "-", 0x2013: "-", 0x2014: "-", 0x2018: "'", 0x2019: "'",
          0x201C: '"', 0x201D: '"', 0x00A0: " ", 0x202F: " "}


def ascii_punct(t):
    return t.translate(_PUNCT)


def strip_fences(t):
    t = t.strip()
    t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    m = re.search(r"\{.*\}", t, re.S)
    return (m.group(0) if m else t).strip()


def parse_verdict(text):
    d = json.loads(strip_fences(text))
    v = str(d.get("verdict", "")).upper()
    if v not in ("PASS", "FAIL") or not isinstance(d.get("issues", []), list):
        raise ValueError("bad shape")
    return {"verdict": v, "issues": [str(i) for i in d.get("issues", [])]}


def groq_hard_fail(status):
    sys.stderr.write(f"[ask] groq {status} - do it yourself\n")
    sys.exit(3)


def draft_once(m, task, gkey):
    """One Groq draft call; retry once on 429/5xx after Retry-After (cap 10s). Other HTTP errors exit 3."""
    for attempt in (1, 2):
        try:
            return chat_openai(GROQ, gkey, m, DRAFT_SYS, task, "groq", "draft")
        except HttpFail as e:
            if e.status in (429,) or e.status >= 500:
                if attempt == 1:
                    wait = min(e.retry_after if e.retry_after is not None else 2, 10)
                    sys.stderr.write(f"[ask] groq {e.status}, retrying once in {wait:g}s" + chr(10))
                    time.sleep(wait)
                    continue
            groq_hard_fail(e.status)


def do_draft(task, gkey):
    try:
        ids = groq_models(gkey)
    except HttpFail as e:
        groq_hard_fail(e.status)
    except Exception as e:
        sys.stderr.write(f"[ask] groq model list failed: {type(e).__name__}\n")
        ids = [GROQ_DRAFT] + GROQ_FAST
    order = ([GROQ_DRAFT] if GROQ_DRAFT in ids else []) + [m for m in GROQ_FAST if m in ids and m != GROQ_DRAFT]
    order += [m for m in ids if m not in order]
    last = None
    for m in order[:6]:
        try:
            return m, draft_once(m, task, gkey)
        except SystemExit:
            raise
        except Exception as e:
            last = e
            sys.stderr.write(f"[ask] groq {m} failed: {type(e).__name__}\n")
    sys.stderr.write(f"[ask] groq no model answered ({type(last).__name__}) - do it yourself\n")
    sys.exit(3)


def groq_check_models(gkey, exclude_vendor):
    ids = [m for m in groq_models(gkey) if m.split("/")[0].lower() != exclude_vendor.lower()]
    return [m for m in GROQ_CHECK if m in ids] + [m for m in ids if m not in GROQ_CHECK]


def try_groq_check(user, gkey, vendor, sysmsg=CHECK_SYS):
    """Return (model, verdict) from the first Groq model that answers with a parseable verdict, else None."""
    if not gkey:
        return None
    try:
        cands = groq_check_models(gkey, vendor)
    except Exception as e:
        sys.stderr.write(f"[ask] groq model list failed: {type(e).__name__}\n")
        return None
    for m in cands[:GROQ_CHECK_TRIES]:
        for attempt in (1, 2):
            try:
                raw = chat_openai(GROQ, gkey, m, sysmsg, user, "groq", "check")
                return m, parse_verdict(raw)
            except SystemExit:
                raise
            except Exception as e:
                sys.stderr.write(f"[ask] groq {m} check failed (try {attempt}): {type(e).__name__}\n")
    sys.stderr.write("[ask] no Groq check model worked; falling back to OpenRouter :free\n")
    return None


def do_check(task, okey, draft_model, gkey="", brief=None):
    vendor = draft_model.split("/")[0]
    sysmsg = CHECK_SYS
    user = "Check this text:\n\n<<<\n" + ascii_punct(task) + "\n>>>"
    if brief:
        sysmsg = CHECK_BRIEF_SYS
        user = "BRIEF:\n<<<\n" + ascii_punct(brief) + "\n>>>\n\nDRAFT:\n<<<\n" + ascii_punct(task) + "\n>>>"
        ri = rule_issues(brief, task)
        if ri:
            return "local-rules", {"verdict": "FAIL", "issues": ri}
    got = try_groq_check(user, gkey, vendor, sysmsg)
    if got:
        return got
    cands = []
    try:
        cands = or_free_models(okey, vendor) if okey else []
    except Exception as e:
        sys.stderr.write(f"[ask] openrouter model list failed: {type(e).__name__}\n")
    tried = 0
    for m in cands:
        if tried >= 6:
            break
        tried += 1
        try:
            raw = chat_openai(OR, okey, m, sysmsg, user, "openrouter", "check")
        except SystemExit:
            raise
        except Exception as e:
            sys.stderr.write(f"[ask] openrouter {m} failed: {type(e).__name__} {getattr(e, 'status', '')}".rstrip() + chr(10))
            if getattr(e, "daily", False):
                sys.stderr.write("[ask] openrouter daily free quota exhausted" + chr(10))
                break
            continue
        for attempt in (1, 2):
            try:
                return m, parse_verdict(raw)
            except Exception:
                if attempt == 1:
                    try:
                        raw = chat_openai(OR, okey, m, sysmsg, user, "openrouter", "check")
                    except SystemExit:
                        raise
                    except Exception:
                        break
        return m, {"verdict": "FAIL", "issues": ["unparseable"]}
    # local fallback (off by default; cloud runs have no Ollama)
    if os.environ.get("ASK_ALLOW_LOCAL") != "1":
        sys.stderr.write("[ask] HARD FAIL: no :free OpenRouter model responded (local fallback off; set ASK_ALLOW_LOCAL=1)"+chr(10))
        sys.exit(3)
    sys.stderr.write("[ask] no :free OpenRouter model responded; falling back to local Ollama\n")
    try:
        raw = chat_local(sysmsg, user, "check")
    except Exception as e:
        sys.stderr.write(f"[ask] HARD FAIL: local fallback failed ({type(e).__name__})\n")
        sys.exit(3)
    for attempt in (1, 2):
        try:
            return LOCAL_MODEL, parse_verdict(raw)
        except Exception:
            if attempt == 1:
                raw = chat_local(sysmsg, user, "check")
    return LOCAL_MODEL, {"verdict": "FAIL", "issues": ["unparseable"]}


def keys_missing():
    sys.stderr.write("helper keys missing - do it yourself"+chr(10))
    sys.exit(3)


def main():
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.error = lambda msg: (sys.stderr.write(f"[ask] bad args: {msg}\n"), sys.exit(4))
    ap.add_argument("--role", choices=["draft", "check"], required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--brief", default=None, help="check role: original task file; enables strict brief-aware checking")
    ap.add_argument("--draft-model", default=GROQ_DRAFT, help="vendor of this model is excluded from check")
    a = ap.parse_args()
    try:
        task = open(a.task, encoding="utf-8").read()
    except OSError as e:
        sys.stderr.write(f"[ask] cannot read task: {e}\n")
        sys.exit(4)
    guard(task)
    brief = None
    if a.brief:
        try:
            brief = open(a.brief, encoding="utf-8").read()
        except OSError as e:
            sys.stderr.write(f"[ask] cannot read brief: {e}"+chr(10))
            sys.exit(4)
        guard(brief)
    if a.role == "draft":
        key = getkey("GROQ_API_KEY")
        if not key:
            keys_missing()
        model, text = do_draft(task, key)
        open(a.out, "w", encoding="utf-8").write(ascii_punct(text) + "\n")
        sys.stderr.write(f"[ask] draft by groq:{model}\n")
    else:
        gkey = getkey("GROQ_API_KEY")
        key = getkey("OPENROUTER_API_KEY")
        if not gkey and not key:
            keys_missing()
        model, res = do_check(task, key, a.draft_model, gkey, brief)
        open(a.out, "w", encoding="utf-8").write(json.dumps(res, indent=2) + "\n")
        sys.stderr.write(f"[ask] check by {model}: {res['verdict']}\n")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[ask] unexpected {type(e).__name__} - do it yourself\n")
        sys.exit(3)
