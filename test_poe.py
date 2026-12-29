#!/usr/bin/env python3
"""Offline tests for the Poe provider in router.py. No network, no keys: router.http is mocked.

    python -m unittest test_poe -v
"""
import importlib, json, os, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

MODELS = {"data": [
    {"id": "claude-haiku-5.5", "owned_by": "Anthropic", "pricing": {"prompt": "0.000000101", "completion": "0.0000005051"}},
    {"id": "qwen3.5-flash-el", "owned_by": "EmpirioLabs AI", "pricing": {"prompt": "0.0000000909", "completion": "0.0000003717"}},
    {"id": "gemini-3-flash", "owned_by": "Google", "pricing": {"prompt": "0.000000404", "completion": "0.0000024242"}},
    {"id": "claude-opus-5.6", "owned_by": "Anthropic", "pricing": {"prompt": "0.0000040404", "completion": "0.000020202"}},
    {"id": "nano-banana-2-lite", "owned_by": "Google", "pricing": {"prompt": "0.0000002525", "completion": "0.0000015152"}},
    {"id": "assistant", "owned_by": "Poe", "pricing": None},
]}
POE_ONLY_ENV = {"POE_API_KEY": "test-not-a-real-key", "ROUTER_PROCESS_ENV_ONLY": "1", "ROUTER_ALLOW_LOCAL": "0",
                "GROQ_API_KEY": "", "OPENROUTER_API_KEY": "", "GEMINI_API_KEY": "", "CEREBRAS_API_KEY": ""}


def load(env):
    for k in ("ROUTER_DISABLE_POE", "ROUTER_LOCAL_ONLY", "ROUTER_FREE_CLOUD_ONLY", "POE_MIN_POINTS", "POE_DAILY_CALLS"):
        os.environ.pop(k, None)
    os.environ.update(env)
    import router
    router = importlib.reload(router)
    tmp = tempfile.mkdtemp(prefix="poetest_")
    router.LOG = os.path.join(tmp, "usage.log")
    router.DIAG = tmp
    router.SWAPLOG = os.path.join(tmp, "swaps.log")
    return router


def fake_http(balance=5000, chat_status=None):
    calls = []

    def h(url, key=None, body=None, timeout=120):
        calls.append(url)
        if url.endswith("/usage/current_balance"):
            return {"current_point_balance": balance}
        if url.endswith("/models"):
            return MODELS
        if url.endswith("/chat/completions"):
            if chat_status:
                import router as r
                raise r.HttpFail(chat_status)
            return {"choices": [{"message": {"content": "OK from " + body["model"]}}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}}
        raise AssertionError("unexpected url " + url)
    return h, calls


class PoeTests(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_no_key_means_skipped(self):
        r = load({**POE_ONLY_ENV, "POE_API_KEY": ""})
        h, calls = fake_http()
        with mock.patch.object(r, "http", h):
            self.assertEqual([c for c in r.candidates("drafter") if c[0] == "poe"], [])
        self.assertFalse(any("poe.com" in c for c in calls))

    def test_poe_is_last_cloud_step_before_local(self):
        r = load(POE_ONLY_ENV)
        self.assertIn("poe", r.CHAIN)
        self.assertEqual(r.CHAIN.index("poe"), r.CHAIN.index("ollama") - 1)
        self.assertGreater(r.CHAIN.index("poe"), r.CHAIN.index("openrouter"))

    def test_disable_flags(self):
        for flag in ("ROUTER_DISABLE_POE", "ROUTER_LOCAL_ONLY", "ROUTER_FREE_CLOUD_ONLY"):
            r = load({**POE_ONLY_ENV, flag: "1"})
            self.assertNotIn("poe", r.CHAIN, flag)

    def test_only_cheap_text_models_cheapest_first(self):
        r = load(POE_ONLY_ENV)
        h, _ = fake_http()
        with mock.patch.object(r, "http", h):
            live = r.live_models("poe", "k")
        self.assertEqual(live, ["qwen3.5-flash-el", "claude-haiku-5.5", "gemini-3-flash"])
        self.assertNotIn("claude-opus-5.6", live)       # too expensive
        self.assertNotIn("nano-banana-2-lite", live)    # image bot
        self.assertNotIn("assistant", live)             # null pricing is not free on Poe

    def test_answers_and_logs_points_not_dollars(self):
        r = load(POE_ONLY_ENV)
        h, _ = fake_http()
        with mock.patch.object(r, "http", h):
            prov, model, text = r.complete("drafter", "sys", "Reply OK")
        self.assertEqual(prov, "poe")
        self.assertEqual(model, "qwen3.5-flash-el")
        rec = json.loads(open(r.LOG).read().splitlines()[-1])
        self.assertEqual((rec["provider"], rec["cost"], rec["note"]), ("poe", 0, "poe-points"))

    def test_low_balance_skips(self):
        r = load({**POE_ONLY_ENV, "POE_MIN_POINTS": "100"})
        h, calls = fake_http(balance=40)
        with mock.patch.object(r, "http", h):
            self.assertEqual(r.candidates("drafter"), [])
        self.assertFalse(any(c.endswith("/chat/completions") for c in calls))

    def test_daily_cap_skips_before_any_network(self):
        r = load({**POE_ONLY_ENV, "POE_DAILY_CALLS": "2"})
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with open(r.LOG, "w") as f:
            for _ in range(2):
                f.write(json.dumps({"ts": now, "provider": "poe"}) + "\n")
        h, calls = fake_http()
        with mock.patch.object(r, "http", h):
            self.assertEqual(r.candidates("drafter"), [])
        self.assertEqual(calls, [])

    def test_402_out_of_points_marks_dead(self):
        r = load(POE_ONLY_ENV)
        h, _ = fake_http(chat_status=402)
        with mock.patch.object(r, "http", h):
            with self.assertRaises(RuntimeError):
                r.complete("drafter", "sys", "hi")
        self.assertIn("poe", r._DEAD)

    def test_checker_avoids_drafter_vendor(self):
        r = load(POE_ONLY_ENV)
        h, _ = fake_http()
        with mock.patch.object(r, "http", h):
            c = r.candidates("checker", exclude_vendor="Anthropic")
        self.assertTrue(c)
        self.assertNotIn(("poe", "claude-haiku-5.5"), c)


if __name__ == "__main__":
    unittest.main(verbosity=2)
