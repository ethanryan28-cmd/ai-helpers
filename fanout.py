#!/usr/bin/env python3
"""fanout.py - command center: run many tasks for ONE project in parallel, each on the right model. Stdlib only.

    python fanout.py --project hoko --tasks tasks.json [--workers 4] [--out handoff/reports]

tasks.json = [{"id": "t1", "lane": "write|code|check|local", "brief": "text or @path/to/file"}, ...]
Lanes: write -> drafter (Groq first)  | code -> builder (Gemini first) | check -> checker (Gemini first)
       local -> Ollama on this PC only (private/unlimited, slow). Any lane falls back along router.py's chain.
Every brief goes through ask.guard (secrets/PII/prices -> BLOCKED, never sent). Free models only; cost must be 0.
Writes <out>/fanout-<project>-YYYYMMDD-HHMM.md (STATUS, PASS/FAIL per task, NOT CHECKED, ## COMPLETE) plus one
output file per task. Exit 0 all ok, 1 some failed (Claude Sonnet handles only those), 4 bad args.
"""
import argparse, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import router  # noqa: E402
import ask  # noqa: E402

ROLE = {"write": "drafter", "code": "builder", "check": "checker"}
SYS = {"drafter": "You are a careful writer. Follow the brief exactly. Plain text, no preamble.",
       "builder": "You are a careful senior engineer. Follow the brief exactly. Output only the requested code or patch.",
       "checker": "You are a strict reviewer. List concrete problems only, quoting the exact words. Say PASS if none."}


def run_one(t, outdir):
    tid, lane = str(t.get("id")), t.get("lane", "write")
    brief = t.get("brief", "")
    if brief.startswith("@"):
        try:
            brief = open(brief[1:], encoding="utf-8").read()
        except OSError as e:
            return tid, lane, "FAIL", f"cannot read brief: {e}", None
    try:
        ask.guard(brief)
    except SystemExit:
        return tid, lane, "BLOCKED", "guard blocked it (secret/PII/price) - Claude does this one", None
    t0 = time.time()
    try:
        if lane == "local":
            if os.environ.get("GITHUB_ACTIONS"):
                return tid, lane, "SKIPPED", "local lane needs the PC", None
            model = router.OLLAMA_MODELS["drafter"][0]
            text = router._chat("ollama", model, SYS["drafter"], brief, 2048, "local", 600)
            who = f"ollama/{model}"
        else:
            role = ROLE.get(lane)
            if not role:
                return tid, lane, "FAIL", "unknown lane", None
            prov, model, text = router.complete(role, SYS[role], brief, max_tokens=3000)
            who = f"{prov}/{model}"
    except SystemExit:
        return tid, lane, "FAIL", "router hard-failed (cost>0 or no models)", None
    except Exception as e:
        return tid, lane, "FAIL", f"{type(e).__name__}: {e}"[:200], None
    path = os.path.join(outdir, f"{tid}.out.txt")
    open(path, "w", encoding="utf-8").write(ask.ascii_punct(text) + "\n")
    return tid, lane, "PASS", f"{who} {time.time() - t0:.1f}s -> {os.path.basename(path)}", path


def main():
    ap = argparse.ArgumentParser()
    ap.error = lambda m: (sys.stderr.write(f"[fanout] bad args: {m}\n"), sys.exit(4))
    ap.add_argument("--project", required=True)
    ap.add_argument("--tasks", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=os.path.join(HERE, "handoff", "reports"))
    a = ap.parse_args()
    try:
        tasks = json.load(open(a.tasks, encoding="utf-8"))
    except Exception as e:
        sys.stderr.write(f"[fanout] cannot read tasks: {e}\n")
        sys.exit(4)
    os.makedirs(a.out, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    outdir = os.path.join(a.out, f"fanout-{a.project}-{stamp}")
    os.makedirs(outdir, exist_ok=True)
    with ThreadPoolExecutor(max_workers=max(1, min(a.workers, 6))) as ex:
        res = list(ex.map(lambda t: run_one(t, outdir), tasks))
    bad = [r for r in res if r[2] != "PASS"]
    lines = [f"STATUS: {'OK' if not bad else 'FAIL'}", f"project: {a.project}  tasks: {len(res)}  failed/blocked: {len(bad)}", ""]
    lines += [f"- {tid} [{lane}] {st}: {msg}" for tid, lane, st, msg, _ in res]
    lines += ["", "NOT CHECKED: output quality. Run `ask.py --role check` or let Claude Sonnet review before use.",
              "Claude Sonnet handles only the non-PASS lines above.", "", "## COMPLETE"]
    rp = os.path.join(a.out, f"fanout-{a.project}-{stamp}.md")
    open(rp, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
