#!/usr/bin/env python3
"""Gate for the claude-automerge workflow (free stand-in for GitHub auto-merge).

Decides whether a PR may be merged without Ethan. Two lanes, both need ALL of:
  - head branch claude/*, head repo == base repo, author is the loop (repo owner or a bot)
  - PR is open, not a draft, targets the default branch, mergeable
  - no changed file (or rename source) is a workflow, secret or permission file
Lane QUEUE (the 22 Nov 2026 rule, unchanged): every changed file is exactly QUEUE.md.
  No check requirement, same as before.
Lane TOOLING (added 28 Nov 2026, Ethan decision a): every changed file is under tools/ai-loop/
  or is QUEUE.md, AND at least one check ran on the head commit AND every check has passed.

Usage:
  automerge_gate.py REPO PR [--dry-run] [--wait SECONDS] [--self-check NAME]
  automerge_gate.py REPO --all-open --dry-run
Exit 0 = decision made (merged, or would merge, or correctly left alone). Exit 2 = error.
Needs the gh CLI authenticated. No third-party packages.
"""
import argparse
import json
import re
import subprocess
import sys
import time

QUEUE = "QUEUE.md"
TOOLING_PREFIX = "tools/ai-loop/"
# Anything matching is never auto-merged, even inside tools/ai-loop/.
BLOCKED = re.compile(
    r"(^|/)\.github/"
    r"|(^|/)\.claude/"
    r"|(^|/)\.env"
    r"|(^|/)CODEOWNERS$"
    r"|(^|/)(settings|settings\.local)\.json$"
    r"|(workflow|secret|credential|permission|token|password|passwd)"
    r"|\.(pem|key|p12|pfx|crt)$"
    r"|(^|/)id_(rsa|ed25519|ecdsa)"
    r"|(^|/)\.\.(/|$)",
    re.IGNORECASE,
)
GOOD_CONCLUSIONS = {"success", "skipped", "neutral"}


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def gh_json(*args):
    out = gh(*args)
    return json.loads(out) if out.strip() else None


def paged(path):
    """gh api --paginate prints one JSON array per page; merge them."""
    out = gh("api", path, "--paginate")
    items, dec, i = [], json.JSONDecoder(), 0
    out = out.strip()
    while i < len(out):
        obj, j = dec.raw_decode(out, i)
        items.extend(obj if isinstance(obj, list) else [obj])
        i = j
        while i < len(out) and out[i].isspace():
            i += 1
    return items


def changed_paths(files):
    paths = []
    for f in files:
        paths.append(f["filename"])
        if f.get("previous_filename"):
            paths.append(f["previous_filename"])
    return paths


def check_state(repo, sha, self_check):
    """Returns (ok, detail). ok False means a check failed or none ran; None means still running."""
    runs = gh_json("api", f"repos/{repo}/commits/{sha}/check-runs?per_page=100")["check_runs"]
    runs = [r for r in runs if r["name"] != self_check]
    if not runs:
        return False, "no checks ran on the head commit"
    pending = [r["name"] for r in runs if r["status"] != "completed"]
    failed = [f'{r["name"]}={r["conclusion"]}' for r in runs
              if r["status"] == "completed" and r["conclusion"] not in GOOD_CONCLUSIONS]
    if failed:
        return False, "checks not passing: " + ", ".join(failed)
    if pending:
        return None, "checks still running: " + ", ".join(pending)
    return True, f"{len(runs)} checks passed"


def decide(repo, pr_num, wait, self_check):
    """Returns (lane or None, reason)."""
    pr = gh_json("api", f"repos/{repo}/pulls/{pr_num}")
    owner = repo.split("/")[0]
    head, base = pr["head"], pr["base"]
    if pr["state"] != "open":
        return None, f'PR is {pr["state"]}'
    if pr.get("draft"):
        return None, "draft"
    if not head["ref"].startswith("claude/"):
        return None, f'branch {head["ref"]} is not claude/*'
    if head["repo"] is None or head["repo"]["full_name"] != repo:
        return None, "head is from a fork"
    login, utype = pr["user"]["login"], pr["user"]["type"]
    if login != owner and utype != "Bot":
        return None, f"author {login} is not the loop account or a bot"
    if base["ref"] != base["repo"]["default_branch"]:
        return None, f'targets {base["ref"]}, not the default branch'
    files = paged(f"repos/{repo}/pulls/{pr_num}/files?per_page=100")
    if not files:
        return None, "no changed files"
    if pr.get("changed_files", len(files)) > len(files):
        return None, "file list truncated, cannot verify"
    paths = changed_paths(files)
    hit = sorted({p for p in paths if BLOCKED.search(p)})
    if hit:
        return None, "workflow/secret/permission-style file changed: " + ", ".join(hit)
    names = {f["filename"] for f in files}
    if names == {QUEUE}:
        return "QUEUE", "QUEUE.md only"
    stray = sorted(p for p in paths if p != QUEUE and not p.startswith(TOOLING_PREFIX))
    if stray:
        return None, "files outside tools/ai-loop/ and QUEUE.md: " + ", ".join(stray)
    # Tooling lane: checks must pass. Mergeability is only knowable after GitHub computes it.
    if pr.get("mergeable") is False:
        return None, "not mergeable (conflicts)"
    deadline = time.time() + wait
    while True:
        ok, detail = check_state(repo, head["sha"], self_check)
        if ok is None and time.time() < deadline:
            time.sleep(20)
            continue
        if ok is not True:
            return None, detail if ok is False else detail + " (gave up waiting)"
        return "TOOLING", detail


def merge(repo, pr_num):
    gh("pr", "merge", str(pr_num), "--repo", repo, "--squash", "--delete-branch")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("pr", nargs="?")
    ap.add_argument("--all-open", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--wait", type=int, default=0, help="seconds to wait for running checks")
    ap.add_argument("--self-check", default="merge", help="check-run name of this job, ignored")
    a = ap.parse_args()
    if a.all_open == bool(a.pr):
        ap.error("give a PR number or --all-open")
    prs = ([p["number"] for p in gh_json("pr", "list", "--repo", a.repo, "--state", "open",
                                          "--limit", "200", "--json", "number")]
           if a.all_open else [int(a.pr)])
    rc = 0
    for n in prs:
        try:
            lane, why = decide(a.repo, n, a.wait, a.self_check)
        except Exception as e:  # fail closed
            print(f"{a.repo}#{n}: ERROR {e}")
            rc = 2
            continue
        if lane is None:
            print(f"{a.repo}#{n}: LEAVE ({why})")
        elif a.dry_run:
            print(f"{a.repo}#{n}: WOULD MERGE lane={lane} ({why})")
        else:
            try:
                merge(a.repo, n)
                print(f"{a.repo}#{n}: MERGED lane={lane} ({why})")
            except Exception as e:
                print(f"{a.repo}#{n}: ERROR merge failed: {e}")
                rc = 2
    return rc


if __name__ == "__main__":
    sys.exit(main())
