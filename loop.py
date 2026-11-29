#!/usr/bin/env python3
"""loop.py - one self-improving loop run on one repo. Free models build, Claude only handles escalations.

  python loop.py --repo ~/omnirotate-research [--no-push] [--no-aider] [--task-id ID]

Each run:
  1 read LEARNINGS.md + QUEUE.md   2 pick the top open [loop] task   3 Aider (builder model from router.py) makes the change
  4 tests + lint, then the checker model reviews the diff   5 only if BOTH pass: commit to claude/loop-* + open a PR
  (auto-merge only on Ethan's own repos, only docs/tests-only diffs that delete at most 2 existing lines)   6 append to LEARNINGS.md
  7 write reports/loop-YYYY-MM-DD.md.   Two failures in a row on one task -> NEEDS-CLAUDE.md, next task.

State (LEARNINGS.md, NEEDS-CLAUDE.md, loop-state.json, reports/) lives on the branch claude/loop-reports, never on the default branch.

HARD LIMITS (enforced in code, repeated in the builder prompt):
  never touch prices, discounts, eBay relists/listings, order fulfilment/tracking, payments, Supabase migrations;
  never post to socials or send email; never push to the default branch.
  Shared repos: FormFinder = PR-only, no auto-merge. symbasis-site (Brendan's) = local only, NO push at all.
Task format in QUEUE.md (explicit opt-in):  - [ ] [loop] what to do (files: a.md, test/x.test.js)
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import router  # noqa: E402

OWNER_OK = "ethanryan28-cmd"          # auto-merge only on repos owned by Ethan
REPORT_BRANCH = "claude/loop-reports"
LOCAL_ONLY = {"symbasis-site"}        # Brendan's: no push, no PR, no workflow
PR_ONLY = {"FormFinder", "formfinder-landing", "symbasis-site"}  # never auto-merge (shared with Carl / Brendan)
MAX_FILES, MAX_LINES = 8, 400
FORBID_WORDS = re.compile(
    r"pric(?:e|es|ing)|discount|coupon|relist|ebay|listing|fulfil|tracking|payment|stripe|checkout|refund|"
    r"supabase|migration|\.sql\b|tweet|instagram|facebook|post to social|send (?:an? )?email|newsletter|klaviyo|gmail|"
    r"\.env|secret|token|api[_-]?key|password|credential", re.I)
FORBID_PATH = re.compile(
    r"(^|/)(\.env[^/]*|\.github/|migrations?/|supabase/|node_modules/|\.git/)|\.sql$|pric(?:e|ing)|discount|relist|ebay|"
    r"fulfil|tracking|payment|stripe|credential|secret", re.I)
SECRET_RX = re.compile(r"(gsk_[A-Za-z0-9]{20,}|sk-or-[A-Za-z0-9-]{20,}|ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{12,}|"
                       r"-----BEGIN [A-Z ]*PRIVATE KEY|(?:api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"\s]{12,})", re.I)
DOC_EXT = (".md", ".txt", ".rst")
MAX_REMOVED_AUTOMERGE = 2   # lines a diff may delete and still auto-merge (0-2 covers an EOF newline or a list tail)
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)/|\.(test|spec)\.[jt]sx?$|(^|/)test_[^/]*\.py$")

BUILDER_RULES = (
    "You are the builder in an automated loop. Make the smallest correct change that does the task, in the listed files only. "
    "HARD LIMITS: never touch prices, discounts, eBay relists or listings, order fulfilment or tracking, payments, Supabase migrations, "
    "secrets or .env files; never post to socials or send email; never edit .github/. Do not add dependencies. "
    "Use Australian spelling in prose. If the task needs any of the forbidden things, change nothing and say so.")


def now():
    return datetime.now(timezone.utc)


def sh(cmd, cwd=None, timeout=600, env=None, check=False):
    e = dict(os.environ)
    e.update(env or {})
    try:
        p = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=e, stdin=subprocess.DEVNULL)
        out = (p.stdout or "") + (p.stderr or "")
        code = p.returncode
    except subprocess.TimeoutExpired as ex:
        out, code = f"TIMEOUT after {timeout}s\n{(ex.stdout or b'')[-500:] if isinstance(ex.stdout, (bytes, str)) else ''}", 124
    except FileNotFoundError as ex:
        out, code = str(ex), 127
    if check and code != 0:
        raise RuntimeError(f"command failed ({code}): {cmd}\n{out[-800:]}")
    return code, out


def git(args, cwd, **kw):
    return sh(["git"] + args, cwd=cwd, **kw)


def redact(t):
    t = SECRET_RX.sub("[REDACTED]", t or "")
    for k in ("GROQ_API_KEY", "OPENROUTER_API_KEY", "CEREBRAS_API_KEY", "OLLAMA_API_KEY", "GEMINI_API_KEY", "GH_TOKEN", "GITHUB_TOKEN"):
        v = os.environ.get(k)
        if v and len(v) > 8:
            t = t.replace(v, "[REDACTED]")
    return t


class Repo:
    def __init__(self, path):
        self.path = os.path.abspath(os.path.expanduser(path))
        self.name = os.path.basename(self.path.rstrip("/\\"))
        c, url = git(["remote", "get-url", "origin"], self.path)
        self.remote = url.strip() if c == 0 else ""
        m = re.search(r"github\.com[:/]([^/]+)/([^/.]+)", self.remote)
        self.owner, self.slug = (m.group(1), m.group(2)) if m else ("", self.name)
        self.local_only = self.name in LOCAL_ONLY or self.slug in LOCAL_ONLY or not self.remote
        self.pr_only = self.name in PR_ONLY or self.slug in PR_ONLY or self.owner != OWNER_OK
        self.default = self._default_branch()

    def _default_branch(self):
        c, o = git(["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], self.path)
        if c == 0 and "/" in o:
            return o.strip().split("/", 1)[1]
        for b in ("main", "master"):
            if git(["rev-parse", "--verify", "-q", f"refs/remotes/origin/{b}"], self.path)[0] == 0 or \
               git(["rev-parse", "--verify", "-q", f"refs/heads/{b}"], self.path)[0] == 0:
                return b
        return "main"

    def base_ref(self):
        if self.local_only:
            return self.default if git(["rev-parse", "--verify", "-q", self.default], self.path)[0] == 0 else "HEAD"
        git(["fetch", "-q", "origin", self.default], self.path, timeout=180)
        return f"origin/{self.default}"


# ---------- state on the reports branch ----------
class State:
    FILES = ("LEARNINGS.md", "NEEDS-CLAUDE.md", "loop-state.json")

    def __init__(self, repo):
        self.repo, self.tmp = repo, None
        self.files = {}
        self.has_branch = False
        self._load()

    def _show(self, name):
        for ref in (f"origin/{REPORT_BRANCH}", REPORT_BRANCH):
            c, o = git(["show", f"{ref}:{name}"], self.repo.path)
            if c == 0:
                self.has_branch = True
                return o
        return None

    def _load(self):
        if not self.repo.local_only:
            git(["fetch", "-q", "origin", REPORT_BRANCH], self.repo.path, timeout=120)
        for f in self.FILES:
            self.files[f] = self._show(f)
        self.data = json.loads(self.files["loop-state.json"] or "{}") if True else {}
        self.data.setdefault("tasks", {})

    def learnings(self):
        return self.files["LEARNINGS.md"] or "# LEARNINGS\n"

    def commit(self, report_name, report_text, summary, extra_files=None):
        """Write state + report to the reports branch via a temp worktree; push unless local-only/--no-push."""
        r = self.repo
        wt = tempfile.mkdtemp(prefix="loop-rep-")
        os.rmdir(wt)
        base = None
        for ref in (f"origin/{REPORT_BRANCH}", REPORT_BRANCH):
            if git(["rev-parse", "--verify", "-q", ref], r.path)[0] == 0:
                base = ref
                break
        if base:
            git(["worktree", "add", "-q", "-B", REPORT_BRANCH, wt, base], r.path, check=True)
        else:
            git(["worktree", "add", "-q", "--detach", wt, r.base_ref()], r.path, check=True)
            git(["checkout", "-q", "--orphan", REPORT_BRANCH], wt, check=True)
            git(["rm", "-rfq", "--ignore-unmatch", "."], wt)
        try:
            for f in self.FILES:
                v = self.files.get(f)
                if f == "loop-state.json":
                    v = json.dumps(self.data, indent=1)
                if v is not None:
                    open(os.path.join(wt, f), "w", encoding="utf-8", newline="\n").write(v)
            os.makedirs(os.path.join(wt, "reports"), exist_ok=True)
            p = os.path.join(wt, "reports", report_name)
            old = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
            open(p, "w", encoding="utf-8", newline="\n").write(old + report_text)
            open(os.path.join(wt, "reports", "loop-latest.json"), "w", encoding="utf-8").write(json.dumps(summary, indent=1))
            for name, txt in (extra_files or {}).items():
                open(os.path.join(wt, name), "w", encoding="utf-8", newline="\n").write(txt)
            git(["add", "-A"], wt)
            ident = ["-c", "user.name=ai-helpers loop", "-c", "user.email=loop@users.noreply.github.com"]
            c, o = git(ident + ["commit", "-q", "-m", f"loop report {summary['repo']} {summary['status']} {summary['ts']}"], wt)
            pushed = "local-only"
            if not r.local_only and not NO_PUSH:
                c2, o2 = git(["push", "-q", "origin", REPORT_BRANCH], wt, timeout=180)
                if c2 != 0:  # rebase on a racing run, once
                    git(["pull", "-q", "--rebase", "origin", REPORT_BRANCH], wt, timeout=180)
                    c2, o2 = git(["push", "-q", "origin", REPORT_BRANCH], wt, timeout=180)
                pushed = "pushed" if c2 == 0 else f"PUSH FAILED: {redact(o2)[-200:]}"
            return pushed
        finally:
            git(["worktree", "remove", "--force", wt], r.path)


NO_PUSH = False


# ---------- queue ----------
TASK_RX = re.compile(r"^\s*[-*]\s*\[ \]\s*(.*\[loop\].*)$", re.I)


def parse_tasks(queue_text):
    out = []
    for line in (queue_text or "").splitlines():
        m = TASK_RX.match(line)
        if not m:
            continue
        text = m.group(1).strip()
        fm = re.search(r"\(files?:\s*([^)]*)\)", text, re.I)
        files = [f.strip() for f in fm.group(1).split(",") if f.strip()] if fm else []
        title = re.sub(r"\[loop\]|\(files?:[^)]*\)", "", text, flags=re.I).strip(" -:")
        tid = hashlib.sha1(text.lower().encode()).hexdigest()[:8]
        out.append({"id": tid, "title": title, "files": files, "line": line})
    return out


def blocked_reason(task, repo=None):
    if FORBID_WORDS.search(task["title"]):
        return "task text mentions a hard-limit area"
    for f in task["files"]:
        if FORBID_PATH.search(f.replace("\\", "/")) or ".." in f or os.path.isabs(f):
            return f"file not allowed: {f}"
    if not task["files"]:
        return "no (files: ...) listed"
    if repo is not None and repo.name.lower().startswith(("omnirotate", "carry-bot")):  # trade/scoring logic never goes to free models
        for f in task["files"]:
            fl = f.replace("\\", "/").lower()
            if not (fl.endswith(DOC_EXT) or TEST_PATH.search(fl)):
                return f"trading repos: docs/tests only, not {f}"
    return None


# ---------- tests / lint ----------
def detect_checks(wt):
    cmds = []
    pj = os.path.join(wt, "package.json")
    if os.path.exists(pj):
        try:
            sc = json.load(open(pj, encoding="utf-8")).get("scripts", {})
        except Exception:
            sc = {}
        if sc.get("test") and "no test specified" not in sc["test"]:
            cmds.append(("test", "npm test --silent"))
        if sc.get("lint"):
            cmds.append(("lint", "npm run lint --silent"))
    tdir = os.path.join(wt, "tests")
    if os.path.isdir(tdir) and any(f.startswith("test_") and f.endswith(".py") for f in os.listdir(tdir)):
        cmds.append(("test", f'"{sys.executable}" -m pytest -q -x tests'))
    return cmds


def prepare(wt):
    if os.path.exists(os.path.join(wt, "package.json")):
        lock = os.path.exists(os.path.join(wt, "package-lock.json"))
        c, o = sh("npm ci --no-audit --no-fund --loglevel=error" if lock else "npm install --no-audit --no-fund --loglevel=error",
                  cwd=wt, timeout=900, env={"CI": "1"})
        if c != 0:
            return f"npm install failed: {o[-300:]}"
        # installing must never show up as a change: put the lockfile back the way the repo has it
        lp = os.path.join(wt, "package-lock.json")
        if lock:
            git(["checkout", "--", "package-lock.json"], wt)
        elif os.path.exists(lp):
            os.remove(lp)
    return None


def run_checks(wt, cmds):
    results = []
    for kind, cmd in cmds:
        c, o = sh(cmd, cwd=wt, timeout=900, env={"CI": "1", "PYTHONIOENCODING": "utf-8"})
        results.append({"kind": kind, "cmd": cmd, "ok": c == 0, "code": c, "tail": redact(o)[-600:]})
    return results


# ---------- checker ----------
CHECK_SYS = ("You are a strict code reviewer in an automated loop. You get a TASK and the git DIFF made for it. "
             "FAIL if the diff does not do the task, is broken or incomplete, touches anything outside the task, adds secrets, "
             "or touches prices, discounts, listings, orders, tracking, payments, migrations, socials or email. "
             "Reply with ONLY JSON: {\"verdict\": \"PASS\" or \"FAIL\", \"issues\": [\"short issue\"]}.")


def parse_verdict(text):
    m = re.search(r"\{.*\}", text, re.S)
    d = json.loads(m.group(0) if m else text)
    v = str(d.get("verdict", "")).upper()
    if v not in ("PASS", "FAIL"):
        raise ValueError("bad verdict")
    return {"verdict": v, "issues": [str(i) for i in d.get("issues", [])]}


def check_diff(task, diff):
    user = f"TASK:\n{task['title']}\n\nDIFF:\n{diff[:12000]}"
    prov, model, res = router.complete("checker", CHECK_SYS, user, max_tokens=3000, parse=parse_verdict)
    return f"{prov}:{model}", res


# ---------- aider ----------
def aider_exe():
    for c in (os.environ.get("AIDER_BIN"), os.path.expanduser("~/.venvs-aider/Scripts/aider.exe"),
              os.path.expanduser("~/.venvs-aider/bin/aider"), shutil.which("aider")):
        if c and os.path.exists(c):
            return c
    return None


def run_aider(wt, task, no_aider):
    """Run Aider in a SANDBOX holding only the task's files (a throwaway git repo), then copy those files back.
    Aider with --yes-always auto-adds every file the model mentions in a reply; the sandbox means nothing else
    (trading logic, .env.example, other source) can ever be read or sent to a free provider."""
    exe = aider_exe()
    if no_aider or not exe:
        return {"ok": False, "why": "aider not installed" if not no_aider else "--no-aider", "model": "-"}
    lm, env, prov, model = router.aider_model("builder")
    sb = tempfile.mkdtemp(prefix="loop-sb-")
    try:
        for f in task["files"]:
            src = os.path.join(wt, f)
            if os.path.isfile(src):
                os.makedirs(os.path.dirname(os.path.join(sb, f)) or sb, exist_ok=True)
                shutil.copyfile(src, os.path.join(sb, f))
        git(["init", "-q"], sb)
        git(["add", "-A"], sb)
        git(["-c", "user.name=loop", "-c", "user.email=loop@localhost", "commit", "-q", "--allow-empty", "-m", "sandbox"], sb)
        msg = BUILDER_RULES + "\n\nTASK: " + task["title"] + "\nEdit only: " + ", ".join(task["files"]) + "."
        cmd = [exe, "--model", lm, "--edit-format", "whole", "--no-auto-commits", "--yes-always", "--map-tokens", "0", "--no-gitignore",
               "--no-pretty", "--no-stream", "--no-check-update", "--no-analytics", "--no-show-model-warnings", "--no-auto-lint",
               "--no-suggest-shell-commands", "--no-detect-urls", "--no-attribute-author", "--no-attribute-committer",
               "--input-history-file", os.path.join(sb, "..", "aider.input.history"),
               "--chat-history-file", os.path.join(sb, "..", "aider.chat.history.md"), "--llm-history-file", os.devnull,
               "--message", msg] + task["files"]
        env = dict(env)
        env.update({"AIDER_ANALYTICS": "false", "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"})
        c, o = sh(cmd, cwd=sb, timeout=900, env=env)
        copied = 0
        for f in task["files"]:
            p = os.path.join(sb, f)
            if os.path.isfile(p):
                dst = os.path.join(wt, f)
                same = os.path.isfile(dst) and open(dst, "rb").read() == open(p, "rb").read()
                if not same:
                    os.makedirs(os.path.dirname(dst) or wt, exist_ok=True)
                    shutil.copyfile(p, dst)
                    copied += 1
        return {"ok": c == 0, "why": "" if c == 0 else f"aider exit {c}: {redact(o)[-300:]}", "model": f"{prov}:{model}",
                "copied": copied, "tail": redact(o)[-400:]}
    finally:
        shutil.rmtree(sb, ignore_errors=True)
        for n in ("aider.input.history", "aider.chat.history.md"):
            try:
                os.remove(os.path.join(tempfile.gettempdir(), n))
            except OSError:
                pass


# ---------- main run ----------
def md_tests(rs):
    return "; ".join(f"{r['kind']} {'PASS' if r['ok'] else 'FAIL'}" for r in rs) or "no tests/lint found"


def finish(repo, state, rep, status, task=None, **kw):
    ts = now()
    summary = {"repo": repo.name, "status": status, "ts": ts.strftime("%Y-%m-%dT%H:%MZ"), "task": task["title"] if task else None,
               "pr": kw.get("pr"), "merged": kw.get("merged", False), "needs_claude": kw.get("needs_claude", []),
               "models": kw.get("models", []), "note": kw.get("note", "")}
    lines = [f"\n## {ts.strftime('%H:%M')} UTC - {repo.name} - {status}\n"]
    lines.append(f"- Task: {task['title'] if task else 'none (no open [loop] task)'}")
    for k in ("note", "pr", "models"):
        if kw.get(k):
            lines.append(f"- {k.capitalize()}: {kw[k]}")
    if kw.get("tests"):
        lines.append(f"- Tests/lint: {md_tests(kw['tests'])}")
    if kw.get("review"):
        lines.append(f"- Checker: {kw['review']}")
    if kw.get("needs_claude"):
        lines.append(f"- NEEDS-CLAUDE: {', '.join(kw['needs_claude'])}")
    lines.append(f"- HELPERS: models {', '.join(kw.get('models', [])) or '-'} - cost $0")
    text = "\n".join(lines) + "\n"
    learn = kw.get("learn")
    if learn:
        state.files["LEARNINGS.md"] = state.learnings().rstrip() + f"\n- {ts.strftime('%Y-%m-%d')} [{status}] {task['title'] if task else ''}: {learn}\n"
    if not kw.get("dry_state"):
        pushed = state.commit(f"loop-{ts.strftime('%Y-%m-%d')}.md", text, summary, kw.get("extra_files"))
    else:
        pushed = "skipped"
    print(redact(text))
    print(f"[loop] report: {pushed}")
    return 0 if status not in ("ERROR",) else 1


def main():
    global NO_PUSH
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--no-aider", action="store_true")
    ap.add_argument("--task-id")
    ap.add_argument("--probe", action="store_true", help="print tasks=N (eligible [loop] tasks) and exit; no models, no writes")
    a = ap.parse_args()
    NO_PUSH = a.no_push
    repo = Repo(a.repo)
    print(f"[loop] {repo.name} owner={repo.owner or '-'} default={repo.default} local_only={repo.local_only} pr_only={repo.pr_only}")
    if a.probe:
        qp = os.path.join(repo.path, "QUEUE.md")
        ts = parse_tasks(open(qp, encoding="utf-8").read()) if os.path.exists(qp) else []
        n = sum(1 for t in ts if not blocked_reason(t, repo))
        if n == 0 and os.environ.get("LOOP_NO_SEED") != "1" and seed_due(State(repo)):
            n = 1  # nothing queued: one auto-seeded docs/tests task per ~day (keeps Actions minutes in budget)
        print(f"tasks={n}")
        if os.environ.get("GITHUB_OUTPUT"):
            open(os.environ["GITHUB_OUTPUT"], "a").write(f"tasks={n}" + chr(10))
        return 0
    state = State(repo)
    base = repo.base_ref()
    wt = tempfile.mkdtemp(prefix="loop-wt-")
    os.rmdir(wt)
    git(["worktree", "add", "-q", "--detach", wt, base], repo.path, check=True)
    try:
        return run(repo, state, wt, a)
    except SystemExit:
        raise
    except Exception as e:
        return finish(repo, state, None, "ERROR", None, note=redact(f"{type(e).__name__}: {e}")[:300],
                      learn=f"run crashed: {type(e).__name__}")
    finally:
        git(["worktree", "remove", "--force", wt], repo.path)


SEED_SYS = ("You improve a software repo through small, safe changes. Reply with ONLY one line in this exact format:\n"
            "- [ ] [loop] <imperative task, max 15 words> (files: <one existing file path>)\n"
            "Choose one file from the list. Only docs (.md/.txt) or test files. Examples: fix typos or unclear steps in a README, "
            "document an undocumented script, add one missing small unit test. Never mention prices, listings, orders, payments, secrets, social posts or email.")


def seed_due(state, hours=None):
    hours = hours if hours is not None else float(os.environ.get("LOOP_SEED_HOURS", "20"))
    try:
        last = datetime.fromisoformat(state.data.get("seed_at", "1970-01-01T00:00:00+00:00"))
    except ValueError:
        return True
    return (now() - last).total_seconds() > hours * 3600


def auto_seed(wt, repo, state):
    """When QUEUE.md has no usable [loop] task, ask the drafter for one safe docs/tests task so the repo still improves daily.
    Returns a task dict or None. Same blocked_reason() limits as any human-queued task; never repeats a title."""
    r = subprocess.run(["git", "ls-files"], cwd=wt, capture_output=True, text=True)
    if not seed_due(state):
        return None
    files = [f for f in r.stdout.splitlines() if (f.lower().endswith(DOC_EXT) or TEST_PATH.search(f.lower()))
             and not FORBID_PATH.search(f) and os.path.getsize(os.path.join(wt, f)) < 40000][:80]
    if not files:
        return None
    done = state.data.setdefault("seeded", [])
    user = "Files you may choose from:\n" + "\n".join(files) + "\nAlready done (do not repeat): " + "; ".join(done[-15:])
    try:
        _, _, text = router.complete("drafter", SEED_SYS, user, max_tokens=200)
    except Exception as e:
        print(f"[loop] auto-seed skipped: {type(e).__name__}")
        return None
    for line in text.splitlines():
        t = next(iter(parse_tasks(line.strip())), None)
        if not t or t["title"] in done or any(f not in files for f in t["files"]) or blocked_reason(t, repo):
            continue
        done.append(t["title"])
        state.data["seed_at"] = now().isoformat()
        print(f"[loop] auto-seeded: {t['title']}")
        return t
    return None


def run(repo, state, wt, a):
    queue = open(os.path.join(wt, "QUEUE.md"), encoding="utf-8").read() if os.path.exists(os.path.join(wt, "QUEUE.md")) else ""
    tasks = parse_tasks(queue)
    st = state.data["tasks"]
    needs = []
    pick = None
    for t in tasks:
        if a.task_id and t["id"] != a.task_id:
            continue
        s = st.get(t["id"], {})
        if s.get("escalated") and not a.task_id:
            continue
        why = blocked_reason(t, repo)
        if why:
            st[t["id"]] = {**s, "escalated": True, "why": why}
            needs.append(f"{t['title']} ({why})")
            continue
        branch_exists = (not repo.local_only) and git(["ls-remote", "--exit-code", "--heads", "origin", f"claude/loop-*-{t['id']}"], repo.path)[0] == 0
        if branch_exists and not a.task_id:
            continue  # PR already open for it
        pick = t
        break
    if needs:
        extra = (state.files.get("NEEDS-CLAUDE.md") or "# NEEDS-CLAUDE\n").rstrip() + "\n" + "".join(
            f"- {now().strftime('%Y-%m-%d')} {n}\n" for n in needs)
        state.files["NEEDS-CLAUDE.md"] = extra
    if not pick and not a.task_id and os.environ.get("LOOP_NO_SEED") != "1":
        pick = auto_seed(wt, repo, state)
    if not pick:
        return finish(repo, state, None, "NO-TASK", None, needs_claude=needs, note="no open [loop] task in QUEUE.md")
    print(f"[loop] task {pick['id']}: {pick['title']}")
    learnings_tail = state.learnings()[-1500:]
    pre = prepare(wt)
    cmds = detect_checks(wt)
    base_res = run_checks(wt, cmds) if not pre else []
    baseline_red = bool(pre) or any(not r["ok"] for r in base_res)
    ab = run_aider(wt, pick, a.no_aider)
    models = [ab["model"]] if ab["model"] != "-" else []

    def fail(reason, **kw):
        s = st.setdefault(pick["id"], {"fails": 0})
        s["fails"] = s.get("fails", 0) + 1
        s["last"] = reason
        nc = []
        if s["fails"] >= 2:
            s["escalated"] = True
            nc = [f"{pick['title']} (2 failures in a row: {reason})"] + needs
            state.files["NEEDS-CLAUDE.md"] = (state.files.get("NEEDS-CLAUDE.md") or "# NEEDS-CLAUDE\n").rstrip() + \
                f"\n- {now().strftime('%Y-%m-%d')} {pick['title']} - 2 failures in a row: {reason}\n"
        return finish(repo, state, None, "FAIL", pick, note=reason, models=models, needs_claude=nc or needs,
                      learn=f"failed - {reason[:160]}", **kw)

    if not ab["ok"]:
        return fail(ab["why"] or "aider failed")
    c, names = git(["status", "--porcelain"], wt)
    changed = [l[3:].strip().strip('"') for l in names.splitlines() if l.strip() and not os.path.basename(l[3:].strip().strip('"')).startswith(".aider")]
    if not changed:
        return fail("builder made no change; aider said: " + (ab.get("tail") or "")[-200:].replace("\n", " "))
    bad = [f for f in changed if FORBID_PATH.search(f.replace("\\", "/")) or f.replace("\\", "/") not in
           [x.replace("\\", "/") for x in pick["files"]] and not any(f.replace("\\", "/").startswith(x.rstrip("/") + "/") for x in pick["files"])]
    if bad:
        return fail(f"touched files outside the task or forbidden: {', '.join(bad)[:150]}")
    git(["add", "-A"], wt)
    c, diff = git(["diff", "--cached"], wt)
    c, stat = git(["diff", "--cached", "--numstat"], wt)
    added = sum(int(x.split("\t")[0]) for x in stat.splitlines() if x.split("\t")[0].isdigit())
    removed = sum(int(x.split("\t")[1]) for x in stat.splitlines() if x.split("\t")[1].isdigit())
    if len(changed) > MAX_FILES or added + removed > MAX_LINES:
        return fail(f"diff too large ({len(changed)} files, {added + removed} lines)")
    if SECRET_RX.search(diff):
        return fail("secret-like text in diff")
    docs_only = all(f.lower().endswith(DOC_EXT) for f in changed)
    tests_docs_only = all(f.lower().endswith(DOC_EXT) or TEST_PATH.search(f.replace("\\", "/")) for f in changed)
    after = run_checks(wt, cmds) if not pre else []
    if baseline_red and not docs_only:
        return fail("baseline tests/lint were already red; only docs-only changes allowed", tests=after)
    if any(not r["ok"] for r in after) and not (baseline_red and docs_only):
        return fail("tests/lint failed: " + "; ".join(r["kind"] for r in after if not r["ok"]), tests=after)
    try:
        cm, review = check_diff(pick, redact(diff))
    except RuntimeError as e:
        return fail(f"NOT CHECKED: checker unavailable ({e})", tests=after)
    models.append(cm)
    if review["verdict"] != "PASS":
        return fail("checker FAIL: " + "; ".join(review["issues"])[:200], tests=after, review="FAIL " + "; ".join(review["issues"])[:160])
    # ---- both passed: mark task done, commit to claude/loop-* branch, PR ----
    qpath = os.path.join(wt, "QUEUE.md")
    qt = open(qpath, encoding="utf-8").read().replace(pick["line"], pick["line"].replace("[ ]", "[x]", 1), 1)
    open(qpath, "w", encoding="utf-8", newline="").write(qt)
    branch = f"claude/loop-{now().strftime('%Y%m%d-%H%M')}-{pick['id']}"
    ident = ["-c", "user.name=ai-helpers loop", "-c", "user.email=loop@users.noreply.github.com"]
    git(["checkout", "-q", "-b", branch], wt, check=True)
    git(["add", "-A"], wt)
    git(ident + ["commit", "-q", "-m", f"loop: {pick['title'][:70]}\n\nBuilt by {ab['model']}, reviewed by {cm}. Tests/lint: {md_tests(after)}."], wt, check=True)
    st[pick["id"]] = {"fails": 0, "done": branch}
    nc = state.files.get("NEEDS-CLAUDE.md")
    if nc:  # task is done now: drop its stale escalation line
        state.files["NEEDS-CLAUDE.md"] = "\n".join(x for x in nc.splitlines() if pick["title"][:60] not in x) + "\n"
    if repo.local_only or NO_PUSH:
        return finish(repo, state, None, "PASS-LOCAL", pick, models=models, tests=after, review="PASS",
                      note=f"committed locally on {branch} (no push: {'shared repo' if repo.local_only else '--no-push'}); worktree discarded, branch kept",
                      learn=f"worked - {ab['model']} built, {cm} approved; branch {branch}")
    if git(["rev-parse", "--abbrev-ref", "HEAD"], wt)[1].strip() == repo.default:
        return fail("refusing to push the default branch")
    c, o = git(["push", "-q", "origin", branch], wt, timeout=180)
    if c != 0:
        return fail("push failed: " + redact(o)[-150:])
    body = (f"Opened by the ai-helpers free-model loop.\n\n**Task:** {pick['title']}\n\n**Builder:** {ab['model']}\n**Checker:** {cm} - PASS\n"
            f"**Tests/lint:** {md_tests(after)}\n**Diff:** {len(changed)} file(s), +{added}/-{removed}\n\n"
            f"Hard limits respected: no prices, listings, orders, payments, migrations, socials or email.")
    c, o = sh(["gh", "pr", "create", "--base", repo.default, "--head", branch, "--title", f"loop: {pick['title'][:70]}", "--body", body], cwd=wt, timeout=120)
    pr = o.strip().splitlines()[-1] if c == 0 and o.strip() else None
    if not pr:
        return fail("PR create failed: " + redact(o)[-200:], tests=after)
    merged = False
    # Auto-merge only ADDITIVE docs/tests diffs. A diff that deletes or rewrites existing lines
    # (e.g. a whole-README rewrite) can silently drop rules a free checker does not know about
    # (formfinder-landing#20, 21 Nov 2026), so it stays an open PR for Claude/Ethan to read.
    additive = removed <= MAX_REMOVED_AUTOMERGE
    if (not repo.pr_only) and tests_docs_only and additive and not os.environ.get("LOOP_NO_AUTOMERGE"):
        c, o = sh(["gh", "pr", "merge", pr, "--squash", "--delete-branch"], cwd=wt, timeout=120)
        merged = c == 0
    open_note = ("PR open for review" if additive or not tests_docs_only
                 else f"PR open for review (removes/rewrites {removed} existing lines, not auto-merged)")
    return finish(repo, state, None, "PASS", pick, pr=pr, merged=merged, models=models, tests=after, review="PASS",
                  note="auto-merged (additive docs/tests-only, own repo)" if merged else open_note,
                  learn=f"worked - {ab['model']} built, {cm} approved; {pr}")


if __name__ == "__main__":
    sys.exit(main())
