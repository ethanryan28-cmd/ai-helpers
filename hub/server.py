#!/usr/bin/env python3
"""hub/server.py - private command center for every AI. Stdlib only. Run on the PC; open it from phone/iPad/PC.

    python hub/server.py [--host 127.0.0.1] [--port 8787]

Security: every /api call needs the token in hub/.token (made on first run, printed once). Default bind is 127.0.0.1.
For phone/iPad use Tailscale (private network) and bind to the PC's Tailscale IP: --host 100.x.y.z. Never expose it to the
open internet. Keys stay in the PC's env; the API never returns them. Briefs pass fanout's guard (secrets/PII/prices blocked).
"""
import argparse, hmac, json, os, secrets, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HUB = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HUB)
sys.path.insert(0, ROOT)
import router, fanout  # noqa: E402

JOBS_DIR = os.path.join(HUB, "jobs")
TOKEN_FILE = os.path.join(HUB, ".token")
LANES = {"write", "code", "check", "local"}
MAX_TASKS, MAX_BRIEF, MAX_BODY = 12, 12000, 200000
JOBS, LOCK = {}, threading.Lock()
POOL = ThreadPoolExecutor(max_workers=2)  # jobs at a time; each job fans out up to 4 tasks


def get_token():
    try:
        return open(TOKEN_FILE).read().strip()
    except OSError:
        t = secrets.token_urlsafe(24)
        with open(TOKEN_FILE, "w") as f:
            f.write(t)
        print(f"[hub] NEW TOKEN (shown once, also in hub/.token): {t}")
        return t


TOKEN = None


def run_job(jid, project, tasks):
    outdir = os.path.join(JOBS_DIR, jid)
    os.makedirs(outdir, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(fanout.run_one, t, outdir) for t in tasks]
        for t, f in zip(tasks, futs):
            tid, lane, st, msg, path = f.result()
            text = ""
            if path:
                try:
                    text = open(path, encoding="utf-8").read()[:20000]
                except OSError:
                    pass
            with LOCK:
                JOBS[jid]["results"].append({"id": tid, "lane": lane, "status": st, "note": msg, "text": text})
    with LOCK:
        bad = [r for r in JOBS[jid]["results"] if r["status"] != "PASS"]
        JOBS[jid]["state"] = "done"
        JOBS[jid]["summary"] = f"{len(JOBS[jid]['results']) - len(bad)} ok, {len(bad)} need Claude Sonnet"


def health():
    keys = {n: bool(router.getkey(n)) for n in router.KEYNAMES.values()}
    ollama = False
    try:
        urllib.request.urlopen(router.OLLAMA + "/api/tags", timeout=2)
        ollama = True
    except Exception:
        pass
    return {"keys_set": keys, "ollama_up": ollama, "time": time.strftime("%H:%M:%S")}


class H(BaseHTTPRequestHandler):
    server_version = "hub"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def authed(self):
        got = self.headers.get("X-Hub-Token", "")
        return hmac.compare_digest(got.encode(), TOKEN.encode())

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self.send(200, open(os.path.join(HUB, "index.html"), "rb").read(), "text/html; charset=utf-8")
        if not self.path.startswith("/api/"):
            return self.send(404, {"error": "not found"})
        if not self.authed():
            return self.send(401, {"error": "bad token"})
        if self.path == "/api/health":
            return self.send(200, health())
        if self.path == "/api/jobs":
            with LOCK:
                return self.send(200, [{"id": k, "project": v["project"], "state": v["state"], "summary": v.get("summary", "")}
                                       for k, v in sorted(JOBS.items(), reverse=True)][:20])
        if self.path.startswith("/api/job/"):
            with LOCK:
                j = JOBS.get(self.path.rsplit("/", 1)[1])
                return self.send(200, j) if j else self.send(404, {"error": "no such job"})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/run":
            return self.send(404, {"error": "not found"})
        if not self.authed():
            return self.send(401, {"error": "bad token"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > MAX_BODY:
                return self.send(413, {"error": "too big"})
            req = json.loads(self.rfile.read(n))
            project = str(req.get("project", "misc"))[:40] or "misc"
            tasks = []
            for i, t in enumerate(req.get("tasks", [])[:MAX_TASKS]):
                lane, brief = str(t.get("lane", "write")), str(t.get("brief", ""))
                if lane not in LANES or not brief.strip() or len(brief) > MAX_BRIEF:
                    return self.send(400, {"error": f"task {i+1}: bad lane or brief"})
                tasks.append({"id": f"t{i+1}", "lane": lane, "brief": brief})
            if not tasks:
                return self.send(400, {"error": "no tasks"})
        except Exception:
            return self.send(400, {"error": "bad request"})
        jid = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
        with LOCK:
            JOBS[jid] = {"id": jid, "project": project, "state": "running", "results": [], "summary": ""}
        POOL.submit(run_job, jid, project, tasks)
        self.send(202, {"id": jid})


def main():
    global TOKEN
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8787)
    a = ap.parse_args()
    os.makedirs(JOBS_DIR, exist_ok=True)
    TOKEN = get_token()
    print(f"[hub] http://{a.host}:{a.port}  (token in hub/.token)")
    ThreadingHTTPServer((a.host, a.port), H).serve_forever()


if __name__ == "__main__":
    main()
