#!/usr/bin/env python3
"""rollout.py - add the free-loop workflow + vendored helper to one repo via a PR (never pushes the default branch).

  python rollout.py <repo-path> "<cron>" [node]
Vendors router.py + loop.py into tools/ai-loop/ (ai-helpers is private, so runners cannot clone it).
Prints the PR URL on the last line.
"""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATE = "20261121"

WORKFLOW = '''# Free-model loop: builder/checker are free models (see tools/ai-loop/router.py); Claude only handles escalations.
# Reads QUEUE.md for "- [ ] [loop] ... (files: ...)" tasks. Never touches prices, listings, orders, payments, migrations,
# socials or email; never pushes the default branch (PRs only; reports go to branch claude/loop-reports).
# Cron is every 12h to fit the 2000 free private-repo Actions minutes; UTC; GitHub may start late.
name: free-loop
on:
  schedule:
    - cron: "__CRON__"
  workflow_dispatch:
permissions:
  contents: write
  pull-requests: write
concurrency:
  group: free-loop
  cancel-in-progress: false
jobs:
  loop:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    env:
      GROQ_API_KEY: ${{ secrets.GROQ_API_KEY }}
      OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}
      CEREBRAS_API_KEY: ${{ secrets.CEREBRAS_API_KEY }}
      OLLAMA_API_KEY: ${{ secrets.OLLAMA_API_KEY }}
      GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
      GH_TOKEN: ${{ github.token }}
      PYTHONIOENCODING: utf-8
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Probe for open [loop] tasks
        id: probe
        run: python tools/ai-loop/loop.py --repo . --probe
__NODE__      - name: Install Aider (only when there is work)
        if: steps.probe.outputs.tasks != '0'
        run: pip install --quiet aider-chat pytest
      - name: Run the loop
        run: python tools/ai-loop/loop.py --repo .
'''
NODE = '''      - uses: actions/setup-node@v4
        if: steps.probe.outputs.tasks != '0'
        with:
          node-version: 20
'''


def sh(cmd, cwd=None, check=True):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and p.returncode != 0:
        raise SystemExit(f"FAILED {cmd}: {(p.stdout + p.stderr)[-500:]}")
    return (p.stdout + p.stderr).strip()


def main():
    repo = os.path.abspath(os.path.expanduser(sys.argv[1]))
    cron = sys.argv[2]
    node = len(sys.argv) > 3 and sys.argv[3] == "node"
    sh(["git", "fetch", "-q", "origin"], repo)
    default = sh(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], repo, check=False).split("/")[-1] or "main"
    if sh(["git", "rev-parse", "--verify", "-q", f"origin/{default}"], repo, check=False) == "":
        default = "main"
    wt = os.path.join(tempfile.mkdtemp(prefix="rollout-"), "w")
    branch = os.environ.get("ROLLOUT_BRANCH") or f"claude/free-loop-{DATE}"
    sh(["git", "worktree", "add", "-q", "-B", branch, wt, f"origin/{default}"], repo)
    try:
        os.makedirs(os.path.join(wt, "tools", "ai-loop"), exist_ok=True)
        os.makedirs(os.path.join(wt, ".github", "workflows"), exist_ok=True)
        for f in ("router.py", "loop.py"):
            shutil.copyfile(os.path.join(HERE, f), os.path.join(wt, "tools", "ai-loop", f))
        open(os.path.join(wt, "tools", "ai-loop", "README.md"), "w", encoding="utf-8", newline="\n").write(
            "# ai-loop (vendored)\n\nCopy of router.py + loop.py from the private ethanryan28-cmd/ai-helpers repo (sync with ai-helpers/rollout.py).\n"
            "Used by .github/workflows/free-loop.yml. Opt-in tasks in QUEUE.md: `- [ ] [loop] what to do (files: a.md, b.md)`.\n"
            "Hard limits: no prices, listings, orders, payments, migrations, socials or email; never pushes the default branch.\n")
        wf = WORKFLOW.replace("__CRON__", cron).replace("__NODE__", NODE if node else "")
        open(os.path.join(wt, ".github", "workflows", "free-loop.yml"), "w", encoding="utf-8", newline="\n").write(wf)
        sh(["git", "add", "-A"], wt)
        msg = ("Add free-model loop workflow (every 12h) + vendored helper\n\nRuns tools/ai-loop/loop.py: picks the top open [loop] task from QUEUE.md, "
               "free models build and review it, PR only when tests and the checker pass. Reports go to branch claude/loop-reports.\n\n"
               "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>")
        sh(["git", "-c", "user.name=Claude Code", "-c", "user.email=noreply@anthropic.com", "commit", "-q", "-m", msg], wt)
        sh(["git", "-c", "push.negotiate=true", "push", "-q", "-f", "origin", branch], wt)
        body = ("Adds `.github/workflows/free-loop.yml` (cron every 12h + manual dispatch) and the vendored helper in `tools/ai-loop/`.\n\n"
                "- Free models only (Groq, Ollama Cloud and Cerebras if keyed, OpenRouter :free); cost $0.\n- PR-only: never pushes the default branch; reports on `claude/loop-reports`.\n"
                "- Hard limits in code: no prices, discounts, listings, orders, payments, migrations, socials or email.\n\n"
                "🤖 Generated with [Claude Code](https://claude.com/claude-code)")
        # REST only (GraphQL is blocked from cloud Claude Code sessions).
        slug = sh(["git", "remote", "get-url", "origin"], wt).rstrip("/").removesuffix(".git").split("github.com/")[-1]
        out = sh(["gh", "api", f"repos/{slug}/pulls", "-f", f"title={os.environ.get('ROLLOUT_TITLE', 'Add free-model loop workflow')}",
                  "-f", f"head={branch}", "-f", f"base={default}", "-f", f"body={body}", "--jq", ".html_url"], wt, check=False)
        if "github.com" not in out:  # already exists
            owner = slug.split("/")[0]
            out = sh(["gh", "api", f"repos/{slug}/pulls?head={owner}:{branch}&state=open", "--jq", ".[0].html_url"], wt, check=False)
        print(out.splitlines()[-1] if out else "NO PR")
    finally:
        sh(["git", "worktree", "remove", "--force", wt], repo, check=False)


if __name__ == "__main__":
    main()
