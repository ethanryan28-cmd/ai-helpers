#!/usr/bin/env python3
"""digest.py - merge every repo's loop reports into diag/digest-YYYY-MM-DD.md.

The table is built from data (deterministic). The drafter model writes a 3-sentence summary of it and the checker
model verifies that summary against the data; if the checker says FAIL (or models are down) the plain summary is used.
Reads each repo's branch claude/loop-reports via `gh api` (set GH_TOKEN to a token that can read the repos).
Local-only repos (symbasis-site) are read from the local git branch when run on the PC, else marked NOT CHECKED.
This repo is PUBLIC, so the digest holds repo names, statuses, timestamps, PR numbers and counts only. Task text,
PR titles and NEEDS-CLAUDE text come from private repos and are never written out or sent to a model.
"""
import base64, json, os, re, subprocess, sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import router  # noqa: E402

OWNER = "ethanryan28-cmd"
REPOS = ["hoko-collectables", "omnirotate-research", "omnirotate-backend", "formfinder-landing", "cardflow", "carry-bot",
         "neon-sparkle", "dispensed-referrals", "lean-mods", "freelance-platforms", "youtube-channels"]
LOCAL_ONLY = {"symbasis-site": os.path.expanduser("~/symbasis-site")}
NO_REMOTE = ["sideways-site"]
NOT_FOUND = ["E:\\claudecode\\FormFinder (no E: drive on this PC)"]
BRANCH = "claude/loop-reports"


def gh(args):
    p = subprocess.run(["gh"] + args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout


def read_file(repo, path):
    c, o = gh(["api", f"repos/{OWNER}/{repo}/contents/{path}?ref={BRANCH}"])
    if c != 0:
        return None
    try:
        return base64.b64decode(json.loads(o)["content"]).decode("utf-8", "replace")
    except Exception:
        return None


def local_file(path, rel):
    p = subprocess.run(["git", "show", f"{BRANCH}:{rel}"], cwd=path, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.stdout if p.returncode == 0 else None


def prs(repo, since):
    c, o = gh(["pr", "list", "-R", f"{OWNER}/{repo}", "--state", "all", "--limit", "50", "--json",
               "number,title,state,mergedAt,createdAt,url,headRefName"])
    try:
        rows = json.loads(o)
    except Exception:
        return None
    return [r for r in rows if re.match(r"claude/loop-\d{8}-", r["headRefName"]) and r["createdAt"] >= since]


STATUS_RX = r"PASS|PASS-LOCAL|NO-TASK|FAIL|ERROR"


def safe(value, pattern):
    """A field from a private repo's report is published only if it matches a narrow shape."""
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else "-"


def collect(day):
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    data = []
    for r in REPOS:
        latest = read_file(r, "reports/loop-latest.json")
        daily = read_file(r, f"reports/loop-{day}.md")
        needs = read_file(r, "NEEDS-CLAUDE.md")
        data.append({"repo": r, "kind": "github", "latest": json.loads(latest) if latest else None, "daily": daily,
                     "needs": [l for l in (needs or "").splitlines() if l.startswith("- ")][-5:], "prs": prs(r, since)})
    for r, path in LOCAL_ONLY.items():
        latest = local_file(path, "reports/loop-latest.json") if os.path.isdir(path) else None
        data.append({"repo": r, "kind": "local-only", "latest": json.loads(latest) if latest else None, "daily": None, "needs": [], "prs": []})
    return data


def status_of(d):
    if d["kind"] == "local-only" and not d["latest"]:
        return "NOT CHECKED (local-only repo, nothing readable from here)"
    if not d["latest"]:
        if os.environ.get("GITHUB_ACTIONS") and os.environ.get("DIGEST_TOKEN_SET") != "true":
            return "NOT CHECKED (DIGEST_TOKEN secret not set; Actions token cannot read this repo)"
        return "FAIL (no report found on claude/loop-reports)"
    st = d["latest"]["status"]
    return "PASS" if st in ("PASS", "PASS-LOCAL", "NO-TASK") else "FAIL"


def table(data):
    rows = ["| Repo | Status | Last run | PRs opened (24h) | Merged | NEEDS-CLAUDE |", "|---|---|---|---|---|---|"]
    for d in data:
        l = d["latest"] or {}
        prs_ = d["prs"] or []
        merged = sum(1 for p in prs_ if p.get("mergedAt"))
        needs = len(d["needs"])
        ts = safe(l.get("ts"), r"\d{4}-\d{2}-\d{2}T[\d:]{4,8}Z")
        last = safe(l.get("status"), STATUS_RX)
        rows.append(f"| {d['repo']} | {status_of(d)} | {ts} ({last}) | {len(prs_)} | {merged} | {needs} |")
    return "\n".join(rows)


def facts(data):
    out = []
    for d in data:
        l = d["latest"] or {}
        out.append({"repo": d["repo"], "status": status_of(d), "last_status": safe(l.get("status"), STATUS_RX),
                    "prs_opened": len(d["prs"] or []),
                    "prs_merged": sum(1 for p in (d["prs"] or []) if p.get("mergedAt")), "needs_claude": len(d["needs"])})
    return out


def summarise(data):
    f = facts(data)
    plain = (f"{sum(1 for x in f if x['status'] == 'PASS')} of {len(f)} repos PASS, {sum(1 for x in f if x['status'].startswith('FAIL'))} FAIL, {sum(1 for x in f if x['status'].startswith('NOT CHECKED'))} NOT CHECKED; "
             f"{sum(x['prs_opened'] for x in f)} PRs opened and {sum(x['prs_merged'] for x in f)} merged in the last 24 hours; "
             f"{sum(x['needs_claude'] for x in f)} NEEDS-CLAUDE item(s).")
    try:
        prov, model, text = router.complete("drafter", "You write a 3-sentence status summary from JSON facts. Use only the numbers given. "
                                            "Count PASS / FAIL / NOT CHECKED repos exactly from the status field. No invented facts, no advice.", json.dumps(f), max_tokens=500)
    except RuntimeError:
        return plain, "plain summary (drafter unavailable; NOT CHECKED by a model)"

    def parse(t):
        import re
        m = re.search(r"\{.*\}", t, re.S)
        d = json.loads(m.group(0) if m else t)
        if str(d.get("verdict", "")).upper() not in ("PASS", "FAIL"):
            raise ValueError("bad")
        return d
    try:
        cp, cm, v = router.complete("checker", "You verify a summary against JSON facts. FAIL if any number or claim in the SUMMARY is not "
                                    "supported by the FACTS. Reply ONLY JSON {\"verdict\":\"PASS\" or \"FAIL\",\"issues\":[...]}.",
                                    f"FACTS:\n{json.dumps(f)}\n\nSUMMARY:\n{text}", max_tokens=1500, parse=parse)
    except RuntimeError:
        return plain, f"plain summary (checker unavailable; drafter {prov}:{model} output discarded, NOT CHECKED)"
    if str(v["verdict"]).upper() == "PASS":
        return text.strip(), f"drafted by {prov}:{model}, checked by {cp}:{cm}: PASS"
    return plain, f"drafter {prov}:{model} output FAILED check by {cp}:{cm} ({'; '.join(map(str, v.get('issues', [])))[:120]}); plain summary used"


def main():
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    data = collect(day)
    summary, how = summarise(data)
    lines = [f"# Loop digest {day}", "", summary, "", f"_Summary: {how}. The table below is the source of truth._", "", table(data), ""]
    lines.append("## PRs opened by the loop (24h)")
    any_pr = False
    for d in data:
        for p in d["prs"] or []:
            any_pr = True
            lines.append(f"- {d['repo']} #{p['number']} {p['state']}{' (merged)' if p.get('mergedAt') else ''}")
    if not any_pr:
        lines.append("- none")
    lines += ["", "## NEEDS-CLAUDE items"]
    n = [f"- {d['repo']}: {len(d['needs'])} item(s), text in that repo's NEEDS-CLAUDE.md" for d in data if d["needs"]]
    lines += n or ["- none"]
    lines += ["", "## Not in the loop", "- " + "\n- ".join(f"{r}: NO REMOTE (not looped)" for r in NO_REMOTE),
              "- " + "\n- ".join(f"{r}: NOT FOUND" for r in NOT_FOUND),
              "- symbasis-site: Brendan's repo, local-only, no push, no workflow"]
    os.makedirs(os.path.join(HERE, "diag"), exist_ok=True)
    out = os.path.join(HERE, "diag", f"digest-{day}.md")
    open(out, "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
