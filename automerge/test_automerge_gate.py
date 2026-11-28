"""Offline tests for automerge_gate.decide (gh calls stubbed). Run: python test_automerge_gate.py"""
import automerge_gate as g

REPO = "me/r"

def run(files, *, ref="claude/x", author="me", utype="User", checks=None, draft=False,
        fork=False, base="main", mergeable=True, changed=None):
    pr = {"state": "open", "draft": draft, "head": {"ref": ref, "sha": "abc",
          "repo": {"full_name": "other/r" if fork else REPO}},
          "base": {"ref": base, "repo": {"default_branch": "main"}},
          "user": {"login": author, "type": utype}, "mergeable": mergeable,
          "changed_files": changed if changed is not None else len(files)}
    fl = [f if isinstance(f, dict) else {"filename": f} for f in files]
    orig = (g.gh_json, g.paged)
    g.gh_json = lambda *a: pr if a[1].endswith("/pulls/1") else {"check_runs": checks or []}
    g.paged = lambda p: fl
    try:
        return g.decide(REPO, 1, 0, "merge")
    finally:
        g.gh_json, g.paged = orig

ok = [{"name": "tests", "status": "completed", "conclusion": "success"},
      {"name": "merge", "status": "in_progress", "conclusion": None}]
cases = [
    ("queue only, no checks", run(["QUEUE.md"]), "QUEUE"),
    ("tooling + good checks", run(["tools/ai-loop/loop.py", "QUEUE.md"], checks=ok), "TOOLING"),
    ("tooling, no checks", run(["tools/ai-loop/loop.py"]), None),
    ("tooling, failed check", run(["tools/ai-loop/loop.py"], checks=[{"name": "t", "status": "completed", "conclusion": "failure"}]), None),
    ("tooling, pending", run(["tools/ai-loop/loop.py"], checks=[{"name": "t", "status": "queued", "conclusion": None}]), None),
    ("workflow file", run(["tools/ai-loop/loop.py", ".github/workflows/a.yml"], checks=ok), None),
    ("rename out of workflows", run([{"filename": "tools/ai-loop/a.yml", "previous_filename": ".github/workflows/a.yml"}], checks=ok), None),
    ("secret-ish name", run(["tools/ai-loop/secrets.py"], checks=ok), None),
    ("env file", run(["tools/ai-loop/.env"], checks=ok), None),
    ("outside path", run(["tools/ai-loop/a.py", "src/b.py"], checks=ok), None),
    ("CLAUDE.md only", run(["CLAUDE.md"], checks=ok), None),
    ("lookalike prefix", run(["tools/ai-loop-evil/a.py"], checks=ok), None),
    ("wrong branch", run(["QUEUE.md"], ref="feature/x"), None),
    ("fork", run(["QUEUE.md"], fork=True), None),
    ("other human author", run(["QUEUE.md"], author="eve"), None),
    ("bot author", run(["tools/ai-loop/a.py"], author="x[bot]", utype="Bot", checks=ok), "TOOLING"),
    ("draft", run(["QUEUE.md"], draft=True), None),
    ("non-default base", run(["QUEUE.md"], base="dev"), None),
    ("truncated file list", run(["tools/ai-loop/a.py"], checks=ok, changed=500), None),
    ("conflicts", run(["tools/ai-loop/a.py"], checks=ok, mergeable=False), None),
]
bad = 0
for name, (lane, why), want in cases:
    flag = "ok  " if lane == want else "FAIL"
    bad += lane != want
    print(f"{flag} {name}: {lane} - {why}")
raise SystemExit(1 if bad else 0)
