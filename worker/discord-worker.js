// Cloudflare Worker (free tier): Discord Interactions endpoint for the AI Router app.
// Verifies Discord's signature, locks to one user, answers "thinking..." instantly, then triggers the ai-task workflow
// on GitHub Actions, which posts the answer back. Secrets (wrangler secret put): DISCORD_PUBLIC_KEY, GH_TOKEN
// (fine-grained PAT, Actions: read/write on ai-helpers only). Var ALLOWED_USER_ID in wrangler.toml.
const REPO = "ethanryan28-cmd/ai-helpers";
const hex = (s) => Uint8Array.from(s.match(/../g).map((b) => parseInt(b, 16)));

async function verify(req, body, pub) {
  const sig = req.headers.get("x-signature-ed25519"), ts = req.headers.get("x-signature-timestamp");
  if (!sig || !ts) return false;
  const data = new TextEncoder().encode(ts + body);
  for (const alg of ["Ed25519", "NODE-ED25519"]) {
    try {
      const key = await crypto.subtle.importKey("raw", hex(pub), { name: alg, namedCurve: "Ed25519" }, false, ["verify"]);
      return await crypto.subtle.verify(alg, key, hex(sig), data);
    } catch (_) { /* try next algorithm name */ }
  }
  return false;
}
const json = (o) => new Response(JSON.stringify(o), { headers: { "content-type": "application/json" } });

export default {
  async fetch(req, env, ctx) {
    if (req.method !== "POST") return new Response("AI Router", { status: 200 });
    const body = await req.text();
    if (!(await verify(req, body, env.DISCORD_PUBLIC_KEY))) return new Response("bad signature", { status: 401 });
    const i = JSON.parse(body);
    if (i.type === 1) return json({ type: 1 });
    if (i.type !== 2 || i.data?.name !== "ai") return json({ type: 4, data: { content: "Unknown command." } });
    const uid = i.member?.user?.id || i.user?.id;
    if (uid !== env.ALLOWED_USER_ID) return json({ type: 4, data: { content: "Not allowed.", flags: 64 } });
    const opt = Object.fromEntries((i.data.options || []).map((o) => [o.name, o.value]));
    ctx.waitUntil(fetch(`https://api.github.com/repos/${REPO}/actions/workflows/ai-task.yml/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${env.GH_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "ai-router-worker", "X-GitHub-Api-Version": "2022-11-28" },
      body: JSON.stringify({ ref: "main", inputs: { task: String(opt.task || "").slice(0, 8000), mode: opt.mode || "auto", app_id: i.application_id, token: i.token } }),
    }));
    return json({ type: 5 });
  },
};
