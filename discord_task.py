#!/usr/bin/env python3
"""discord_task.py - run one Discord /ai command on free models and post the answer back.

Env: TASK, MODE (auto|draft|build), APP_ID, INTERACTION_TOKEN. Only interaction followups are used (valid ~15 min),
so no bot token is needed here. Routing: code-ish tasks -> build role, everything else -> draft role; a second,
different-vendor model always checks. Uses ask.py (same guard + exit codes). Stdlib only. Cost must stay 0.
"""
import json, os, re, subprocess, sys, tempfile, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = re.compile(r"\b(code|script|function|bug|test|refactor|regex|sql|python|javascript|typescript|css|html|json|yaml|patch|diff)\b", re.I)


def pick_role(task, mode):
    if mode in ("draft", "build"):
        return mode
    return "build" if CODE.search(task) else "draft"


def ask(role, text, extra=()):
    with tempfile.TemporaryDirectory() as d:
        t, o = os.path.join(d, "t.txt"), os.path.join(d, "o.txt")
        open(t, "w", encoding="utf-8").write(text)
        r = subprocess.run([sys.executable, os.path.join(HERE, "ask.py"), "--role", role, "--task", t, "--out", o, *extra],
                           capture_output=True, text=True, timeout=900)
        out = open(o, encoding="utf-8").read() if os.path.exists(o) else ""
        return r.returncode, out, (r.stderr or "").strip().splitlines()[:1]


PROVIDERS = ("groq", "gemini", "cerebras", "openrouter")
SYS = "You are a concise, accurate assistant. Answer the task directly. Australian spelling."


def ask_provider(prov, task, role):
    """One specific free AI (router restricted to that provider). Returns (model, text) or raises."""
    import router
    _, model, text = router.complete(role, SYS, task, max_tokens=1500, timeout=60, max_models=2, only=prov)
    return model, text.strip()


def run_named(task, mode):
    """mode = a provider name -> that AI only; 'all' -> every keyed free AI answers, shown side by side."""
    if len(task) > 12000 or re.search(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*\S{8,}|sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{20,}|gsk_[A-Za-z0-9]{20,}", task):
        return "AI Router: blocked, the task looks like it contains a secret."
    role = pick_role(task, "auto")
    out = []
    for prov in (PROVIDERS if mode == "all" else (mode,)):
        try:
            model, text = ask_provider(prov, task, role)
            out.append(f"**{prov}** ({model.split('/')[-1]}):\n{text[: 1500 if mode != 'all' else 420]}")
        except SystemExit:
            out.append(f"**{prov}**: blocked")
        except Exception as e:
            out.append(f"**{prov}**: no answer ({type(e).__name__}; key missing or rate-limited)")
    return "\n\n".join(out)


def post(app, token, content):
    url = f"https://discord.com/api/v10/webhooks/{app}/{token}/messages/@original"
    req = urllib.request.Request(url, data=json.dumps({"content": content[:1990]}).encode(), method="PATCH",
                                 headers={"Content-Type": "application/json", "User-Agent": "ai-helpers (github.com/ethanryan28-cmd/ai-helpers, 1)"})
    urllib.request.urlopen(req, timeout=30).read()


def main():
    task, mode = os.environ.get("TASK", "").strip(), os.environ.get("MODE", "auto")
    app, token = os.environ["APP_ID"], os.environ["INTERACTION_TOKEN"]
    if not task:
        return post(app, token, "Empty task.")
    if mode in PROVIDERS or mode == "all":
        return post(app, token, run_named(task, mode))
    role = pick_role(task, mode)
    code, draft, err = ask(role, task)
    if code != 0:
        why = {2: "blocked: the task looks like it contains a secret or private data", 3: "no free model answered (keys missing or all rate-limited)"}.get(code, f"helper error {code}")
        return post(app, token, f"AI Router: {why}. {' '.join(err)}"[:1900])
    ccode, verdict, _ = ask("check", draft)
    flag = "checked: OK" if ccode == 0 and '"FAIL"' not in verdict.upper() else "checker flagged it - treat as a draft"
    post(app, token, f"[{role} | {flag}]\n{draft.strip()}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # always answer Discord so the command never hangs
        try:
            post(os.environ["APP_ID"], os.environ["INTERACTION_TOKEN"], f"AI Router crashed: {type(e).__name__}")
        except Exception:
            pass
        sys.exit(1)
