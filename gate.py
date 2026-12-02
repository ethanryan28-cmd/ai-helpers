#!/usr/bin/env python3
"""gate.py - draft -> check -> one redraft -> check, then hand off to Sonnet if still not clean. Stdlib only.

    python gate.py --task brief.txt --out draft.txt [--brief brief.txt]

Exit 0  clean: draft.txt is the free-model draft and the check passed (Sonnet only spot-checks).
Exit 5  ESCALATE: check failed twice. draft.txt holds the latest draft, draft.txt.verdict.json the issues.
        Sonnet takes it from there (ROUTING.md section 6). Never loop more than twice.
Exit 2/3/4  same meaning as ask.py (blocked prompt / helpers down / bad args): Claude does the work itself.
"""
import argparse, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ASK = os.path.join(HERE, "ask.py")


def ask(role, task, out, brief=None):
    cmd = [sys.executable, ASK, "--role", role, "--task", task, "--out", out]
    if brief:
        cmd += ["--brief", brief]
    return subprocess.run(cmd).returncode


def verdict(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {"verdict": "FAIL", "issues": ["unreadable verdict"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--brief", default=None)
    a = ap.parse_args()
    vpath = a.out + ".verdict.json"
    task = a.task
    for attempt in (1, 2):
        rc = ask("draft", task, a.out)
        if rc:
            sys.exit(rc)
        rc = ask("check", a.out, vpath, a.brief or a.task)
        if rc:
            sys.exit(rc)
        v = verdict(vpath)
        if v.get("verdict") == "PASS":
            sys.stderr.write(f"[gate] PASS on attempt {attempt}\n")
            return
        if attempt == 1:
            issues = "; ".join(map(str, v.get("issues", [])))[:2000]
            retry = a.out + ".retry-task.txt"
            with open(a.task, encoding="utf-8") as f:
                body = f.read()
            with open(retry, "w", encoding="utf-8") as f:
                f.write(body + "\n\nFIX THESE ISSUES FROM THE LAST DRAFT:\n" + issues + "\n")
            task = retry
    sys.stderr.write("[gate] ESCALATE: check failed twice -> Sonnet\n")
    sys.exit(5)


if __name__ == "__main__":
    main()
