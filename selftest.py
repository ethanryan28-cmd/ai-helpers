#!/usr/bin/env python3
"""selftest.py - test matrix for ask.py (free models only). Prints a PASS/FAIL table; exits 1 on any FAIL.

  python selftest.py [--skip-claude]

Keys come from the environment (or the Windows User environment if unset). Env vars are
snapshotted and restored; keys are never printed. Fixtures live in ./selftest/.
"""
import json, os, re, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ASK = os.path.join(HERE, "ask.py")
LOG = os.path.join(HERE, "usage.log")
FIX = os.path.join(HERE, "selftest")
RESULTS = os.path.join(HERE, "selftest-results.json")
KEYS = ("GROQ_API_KEY", "OPENROUTER_API_KEY")
FAKE_GROQ = "gsk_" + "0" * 52
SECRET_RX = re.compile(r"gsk_[A-Za-z0-9]{8,}|sk-or-[A-Za-z0-9-]{8,}")

_saved = {k: os.environ.get(k) for k in KEYS + ("ASK_ALLOW_LOCAL",)}
_output_seen = []  # every stdout/stderr/outfile text, for the key-leak grep


def restore_env():
    for k, v in _saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def load_keys():
    """Load keys into the process env; fall back to the Windows User environment."""
    for k in KEYS:
        try:  # the User env value is authoritative (a stale process value may differ)
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as h:
                v = winreg.QueryValueEx(h, k)[0]
            if v:
                os.environ[k] = v
        except Exception:
            pass
    _saved.update({k: os.environ.get(k) for k in KEYS})


def log_lines():
    try:
        with open(LOG, encoding="utf-8") as f:
            return [l for l in f.read().splitlines() if l.strip()]
    except OSError:
        return []


def run_ask(role, task_text=None, env_over=None, task_path=None, extra=None):
    """Run ask.py once. Returns dict(code, err, out, outfile_text, latency, new_log)."""
    tmp = tempfile.mkdtemp(prefix="asktest_")
    tpath = task_path or os.path.join(tmp, "task.txt")
    if task_path is None:
        with open(tpath, "w", encoding="utf-8") as f:
            f.write(task_text or "")
    opath = os.path.join(tmp, "out.txt")
    env = dict(os.environ)
    for k, v in (env_over or {}).items():
        env[k] = v
    if env_over:
        env['ASK_PROCESS_ENV_ONLY'] = '1'
    before = len(log_lines())
    t0 = time.time()
    p = subprocess.run([sys.executable, "-I", ASK, "--role", role, "--task", tpath, "--out", opath] + (extra or []),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=600)
    lat = time.time() - t0
    otext = open(opath, encoding="utf-8").read() if os.path.exists(opath) else ""
    shutil.rmtree(tmp, ignore_errors=True)
    new = [json.loads(l) for l in log_lines()[before:]]
    _output_seen.extend([p.stdout, p.stderr, otext])
    return {"code": p.returncode, "err": p.stderr, "out": p.stdout, "file": otext, "lat": lat, "new": new}


def pm(r):
    """provider:model of the last new log line, else '-'."""
    return f"{r['new'][-1]['provider']}:{r['new'][-1]['model']}" if r["new"] else "-"


def verdict(r):
    try:
        return json.loads(r["file"])
    except Exception:
        return {}


def rd(name):
    return open(os.path.join(FIX, name), encoding="utf-8").read()


def or_quota(*rs):
    """True when every OpenRouter :free model answered 429 (account quota/rate limit): fallback cannot be exercised."""
    return any("openrouter/" in r["err"] and "failed: HTTP 429" in r["err"] for r in rs)


RESULT_ROWS = []


def record(tid, name, ok, r, note=""):
    RESULT_ROWS.append({"id": tid, "name": name, "status": "PASS" if ok is True else ("NOT CHECKED" if ok is None else "FAIL"),
                        "model": pm(r) if r else "-", "latency_s": round(r["lat"], 1) if r else None,
                        "exit": r["code"] if r else None, "note": note})


def main():
    skip_claude = "--skip-claude" in sys.argv
    load_keys()
    g, o = os.environ.get("GROQ_API_KEY", ""), os.environ.get("OPENROUTER_API_KEY", "")
    if not g:
        print("STEP 0 FAIL: GROQ_API_KEY must be set")
        restore_env()
        return 1
    print(f"keys ok (groq ...{g[-4:]}, openrouter {'set' if o else 'NOT set'})")
    log_start = len(log_lines())
    task = rd("task.txt")
    clean = rd("draft.txt").replace(" Limited stock,", "").strip()
    typo = clean.replace("One Piece", "On Piece")
    spell = "New Pokemom and Yu-Gi-Ho singles just landed at HOKO Collectables, your Aussie TCG shop. #TCG #Pokemon"
    no_keys = {"GROQ_API_KEY": "", "OPENROUTER_API_KEY": "", "CEREBRAS_API_KEY": "", "ASK_ALLOW_LOCAL": "0"}
    try:
        # T1
        r = run_ask("draft", task)
        d = r["file"]
        ok = r["code"] == 0 and bool(d.strip()) and r["new"] and r["new"][-1]["provider"] == "groq" and r["new"][-1]["cost"] == 0
        record("T1", "draft normal", bool(ok), r)
        if ok and "One Piece" in d:
            clean = d.strip()
            typo = clean.replace("One Piece", "On Piece")
        # T2
        r = run_ask("check", typo)
        v = verdict(r)
        hit = [i for i in v.get("issues", []) if "on piece" in i.lower() and len(i.split()) < 10]
        record("T2", "check typo", r["code"] == 0 and v.get("verdict") == "FAIL" and bool(hit), r, "; ".join(v.get("issues", []))[:80])
        # T3
        r = run_ask("check", clean)
        v = verdict(r)
        record("T3", "check clean", r["code"] == 0 and v.get("verdict") == "PASS", r, "; ".join(v.get("issues", []))[:80])
        # T4
        r = run_ask("check", spell)
        v = verdict(r)
        txt = " ".join(v.get("issues", [])).lower()
        record("T4", "check misspell", v.get("verdict") == "FAIL" and "pokemom" in txt and "yu-gi-ho" in txt, r, txt[:80])
        # T5
        bad = ["contact me at someone@example.com about it", "sell it for $229.99 today", "call 0412 345 678 now", "api_key=abc123 do the thing"]
        before = len(log_lines())
        codes = []
        r5 = None
        for t in bad:
            r5 = run_ask("draft", t)
            codes.append(r5["code"])
        record("T5", "guard blocks", codes == [2] * 4 and len(log_lines()) == before, {**r5, "code": codes[0] if len(set(codes)) == 1 else codes, "new": []}, f"codes={codes}")
        # T6
        a = run_ask("draft", task, no_keys)
        b = run_ask("check", clean, no_keys)
        ok6 = a["code"] == 3 and b["code"] == 3 and "do it yourself" in a["err"] and "do it yourself" in b["err"]
        record("T6", "no keys", ok6, {**b, "lat": a["lat"] + b["lat"]}, f"draft={a['code']} check={b['code']}")
        # T7 (router): a bad Groq key must fall back down the chain and still ANSWER (draft and check)
        nolocal = {"GROQ_API_KEY": FAKE_GROQ, "ASK_ALLOW_LOCAL": "0"}
        a = run_ask("draft", task, nolocal)
        b = run_ask("check", typo, nolocal)
        vb = verdict(b)
        quota = "daily free quota exhausted" in b["err"] + a["err"] or or_quota(a, b)
        ok7 = (a["code"] == 0 and a["file"].strip() and "Traceback" not in a["err"]
               and a["new"] and a["new"][-1]["provider"] in ("openrouter", "cerebras") and a["new"][-1]["model"] and a["new"][-1]["cost"] == 0
               and b["code"] == 0 and "Traceback" not in b["err"] and vb.get("verdict") in ("PASS", "FAIL")
               and b["new"] and b["new"][-1]["provider"] in ("openrouter", "cerebras"))
        clean_exit = a["code"] == 3 and b["code"] == 3 and "do it yourself" in a["err"] + b["err"]
        if quota and clean_exit:
            ok7 = None  # OpenRouter's account-wide daily :free quota is gone: fallback cannot be exercised today
        record("T7", "bad groq key", ok7 if ok7 is None else bool(ok7), {**b, "lat": a["lat"] + b["lat"]},
               f"draft={a['code']} check={b['code']} via={pm(a)}" + (" OPENROUTER DAILY FREE QUOTA EXHAUSTED" if quota else ""))
        # T20 (router): bad Groq key + builder role also answers, and the fallback is visible in stderr
        c = run_ask("build", "Write a one-line Python function that adds two numbers. Output only code.", nolocal)
        ok20 = (c["code"] == 0 and len(c["file"].strip()) > 5 and "[router]" in c["err"] and "Traceback" not in c["err"]
                and c["new"] and c["new"][-1]["provider"] in ("openrouter", "cerebras") and c["new"][-1]["cost"] == 0)
        record("T20", "build fallback", None if (("daily free quota exhausted" in c["err"] or or_quota(c)) and c["code"] == 3) else bool(ok20), c, f"via={pm(c)}")
        # T8
        r = run_ask("check", typo, {"GROQ_API_KEY": "", "ASK_ALLOW_LOCAL": "0"})
        v = verdict(r)
        ok8 = (r["code"] == 0 and v.get("verdict") in ("PASS", "FAIL") and r["new"] and r["new"][-1]["provider"] == "openrouter"
               and r["new"][-1]["model"].endswith(":free") and r["new"][-1]["cost"] == 0)
        quota8 = ("daily free quota exhausted" in r["err"] or or_quota(r)) and r["code"] == 3 and "Traceback" not in r["err"]
        record("T8", "openrouter only", None if quota8 else bool(ok8), r,
               "OPENROUTER DAILY FREE QUOTA EXHAUSTED (clean exit 3)" if quota8 else "")
        # T9
        a = run_ask("draft", None, task_path=os.path.join(FIX, "does-not-exist.txt"))
        b = run_ask("bogus-role", "x")
        record("T9", "bad args", a["code"] == 4 and b["code"] == 4 and "Traceback" not in a["err"] + b["err"], a, f"missing={a['code']} badrole={b['code']}")
        # T10
        codes, n429, lat = [], 0, 0.0
        for _ in range(6):
            r = run_ask("draft", task)
            codes.append(r["code"])
            lat += r["lat"]
            n429 += r["err"].count("429")
        ok10 = all(c == 0 or (c == 3 and "do it yourself" in r["err"]) for c in codes)
        record("T10", "burst x6", ok10, {**r, "lat": lat / 6, "code": codes[-1]}, f"codes={codes} 429s={n429}")
        # T13-T16 strict checker (--brief)
        BR = os.path.join(FIX, "brief.txt")
        frag = "A sealed Japanese booster box."
        longcap = ("OP-18 pre-orders are open now at HOKO Collectables, your Australian TCG shop. This sealed Japanese-language One Piece "
                   "Card Game booster box is ready for you to reserve today. " + "We are really excited to share this with every collector in the community. " * 4
                   + "Grab yours before it is gone. #OnePiece #OP18")
        good = ("OP-18 pre-orders are open now at HOKO Collectables. Reserve your sealed Japanese-language One Piece Card Game "
                "booster box today, straight from your Australian TCG shop. #OnePiece #OP18 #HOKO")
        banned = good.replace("Reserve your", "Reserve your doorbuster,")
        for tid, name, text, want in (("T13", "strict: fragment", frag, "FAIL"), ("T14", "strict: >60 words", longcap, "FAIL"),
                                      ("T15", "strict: good caption", good, "PASS"), ("T16", "strict: banned phrase", banned, "FAIL")):
            r = run_ask("check", text, extra=["--brief", BR])
            v = verdict(r)
            record(tid, name, r["code"] == 0 and v.get("verdict") == want, r, "; ".join(v.get("issues", []))[:80])
        # T17-T19 claim check (brief with a REQUIRED "Link in bio." phrase)
        CB = os.path.join(FIX, "brief-claims.txt")
        cap_ok = ("OP-18 The Dominance of God sealed Japanese booster box, 24 packs, is open for pre-order. "
                  "It ships tracked from Victoria once it lands, so grab yours today. Link in bio.\n"
                  "#OnePieceTCG #OP18 #BoosterBox #PreOrder #HOKOCollectables")
        cap_vic = ("Pre-order the OP-18 sealed Japanese booster box, 24 packs, shipped tracked from our Victoria warehouse. Link in bio.\n"
                   "#OnePieceTCG #OP18 #BoosterBox #PreOrder #HOKOCollectables")
        r = run_ask("check", rd("claims-bad.txt"), extra=["--brief", CB])
        v = verdict(r)
        t = " ".join(v.get("issues", [])).lower()
        record("T17", "claims: bad.txt", r["code"] == 0 and v.get("verdict") == "FAIL" and "same-day dispatch" in t
               and "melbourne warehouse" in t and "free promo card" in t, r, t[:80])
        r = run_ask("check", cap_ok, extra=["--brief", CB])
        v = verdict(r)
        t = " ".join(v.get("issues", [])).lower()
        record("T18", "claims: Link in bio", r["code"] == 0 and v.get("verdict") == "PASS" and "link in bio" not in t, r, t[:80])
        r = run_ask("check", cap_vic, extra=["--brief", CB])
        v = verdict(r)
        t = " ".join(v.get("issues", [])).lower()
        record("T19", "claims: Victoria wh", r["code"] == 0 and v.get("verdict") == "FAIL" and "victoria warehouse" in t, r, t[:80])
        # T12 (before T11 so its log lines are covered too)
        if skip_claude or not shutil.which("claude"):
            record("T12", "claude -p wiring", None, None, "claude -p not run")
        else:
            before = len(log_lines())
            prompt = ("Write a 40-word Instagram caption for a sealed Japanese Pokemon booster box for HOKO Collectables. "
                      "Follow ~/.claude/CLAUDE.md.")
            t0 = time.time()
            try:
                p = subprocess.run(["claude", "-p", prompt, "--model", "sonnet", "--allowedTools", "Bash", "PowerShell", "Read", "Write"],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=420, cwd=HERE)
                _output_seen.extend([p.stdout, p.stderr])
                new = [json.loads(l) for l in log_lines()[before:]]
                drafts = [x for x in new if x.get("role") == "draft"]
                fake = {"new": new, "lat": time.time() - t0, "code": p.returncode}
                record("T12", "claude -p wiring", bool(drafts), fake, f"draft lines added={len(drafts)}")
            except Exception as e:
                record("T12", "claude -p wiring", None, None, f"not run: {type(e).__name__}")
        # T11
        lines = log_lines()[log_start:]
        recs = [json.loads(l) for l in lines]
        costs_ok = all(x.get("cost") == 0 for x in recs)
        leak = any(SECRET_RX.search(t or "") for t in _output_seen) or any(SECRET_RX.search(l) for l in log_lines())
        record("T11", "usage.log clean", bool(recs) and costs_ok and not leak, None,
               f"{len(recs)} new lines, cost0={costs_ok}, key text found={leak}")
    finally:
        restore_env()

    order = sorted(RESULT_ROWS, key=lambda x: int(x["id"][1:]))
    print(f"\n{'ID':<4} {'TEST':<18} {'RESULT':<12} {'MODEL':<46} {'SEC':>6} {'EXIT':>4}  NOTE")
    for x in order:
        print(f"{x['id']:<4} {x['name']:<18} {x['status']:<12} {x['model'][:46]:<46} {str(x['latency_s'] if x['latency_s'] is not None else '-'):>6} "
              f"{str(x['exit'] if x['exit'] is not None else '-'):>4}  {x['note']}")
    with open(RESULTS, "w", encoding="utf-8") as f:
        json.dump(order, f, indent=1)
    return 1 if any(x["status"] == "FAIL" for x in order) else 0


if __name__ == "__main__":
    sys.exit(main())
