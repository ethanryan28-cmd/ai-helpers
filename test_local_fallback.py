import os
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

import ask
import router as r


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"ROUTER_LOCAL_ONLY": "1"}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(r._DEAD.clear)
        r._DEAD.clear()

    def test_local_catalog_roles_no_cloud_key_lookup(self):
        with patch.object(r, "getkey", side_effect=AssertionError("cloud key accessed")), patch.object(r, "http", return_value={"models": [{"name": "qwen3:8b"}]}) as http:
            for role in r.WANTED:
                self.assertEqual(r.candidates(role), [("ollama", "qwen3:8b")])
            self.assertTrue(all(c.args[0] == r.OLLAMA + "/api/tags" for c in http.call_args_list))

    def test_missing_and_remote_models_fail_closed(self):
        for tags in ([], [{"name": "qwen3.8:27b"}], [{"name": "qwen3:8b", "remote_host": "cloud"}]):
            with self.subTest(tags=tags), patch.object(r, "http", return_value={"models": tags}):
                self.assertEqual(r.candidates("builder"), [])

    def test_local_disabled_never_falls_to_cloud(self):
        with patch.dict(os.environ, {"ROUTER_ALLOW_LOCAL": "0"}), patch.object(r, "getkey", side_effect=AssertionError("cloud key accessed")):
            self.assertEqual(r.candidates("builder"), [])

    def test_http_remote_blocked(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("network accessed")):
            with self.assertRaisesRegex(RuntimeError, "cloud requests forbidden"):
                r.http("https://example.invalid")

    def test_local_generation_limits(self):
        response = {"model": "qwen3:8b", "message": {"content": "done"}, "done_reason": "stop"}
        with patch.object(r, "http", return_value=response) as http, patch.object(r, "usage_log"):
            self.assertEqual(r._chat("ollama", "qwen3:8b", "s", "u", 4096, "builder", 10), "done")
            body = http.call_args.args[2]
            self.assertFalse(body["think"])
            self.assertEqual(body["options"]["num_ctx"], 4096)
            self.assertEqual(body["options"]["num_predict"], 1024)

    def test_local_large_input_refuses_before_call(self):
        with patch.object(r, "http", side_effect=AssertionError("unexpected call")):
            with self.assertRaisesRegex(RuntimeError, "split"):
                r._chat("ollama", "qwen3:8b", "s", "x" * 7000, 1024, "builder", 10)

    def test_local_remote_or_truncated_response_refuses(self):
        for extra in ({"remote_host": "cloud"}, {"model": "different"}, {"done_reason": "length"}):
            with self.subTest(extra=extra), patch.object(r, "http", return_value=dict({"model": "qwen3:8b", "message": {"content": "partial"}}, **extra)):
                with self.assertRaises(RuntimeError):
                    r._chat("ollama", "qwen3:8b", "s", "u", 1024, "builder", 10)

    def test_cloud_budget_reserves_local_attempt(self):
        cands = [("groq", str(i)) for i in range(8)] + [("ollama", "qwen3:8b")]
        with patch.object(r, "candidates", return_value=cands), patch.object(r, "_chat", side_effect=[RuntimeError("capped"), "edited"]):
            self.assertEqual(r.complete("builder", "s", "u", max_models=2), ("ollama", "qwen3:8b", "edited"))

    def test_unverified_groq_billing_is_skipped(self):
        with patch.dict(os.environ, {"ROUTER_LOCAL_ONLY": "0", "ROUTER_FREE_CLOUD_ONLY": "1"}), patch.object(r, "getkey", return_value="fixture"), patch.object(r, "live_models", return_value=["example/code:free"]) as models:
            self.assertEqual(r.candidates("builder"), [("openrouter", "example/code:free")])
            self.assertTrue(all(call.args[0] == "openrouter" for call in models.call_args_list))

    def test_hermes_settings_read_in_place_only_for_free_cloud(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "hermes" / ".env"
            path.parent.mkdir()
            original = 'OPENROUTER_API_KEY="fixture-or"\nGROQ_API_KEY=fixture-groq\nDISCORD_BOT_TOKEN=unrelated-fixture\n'
            path.write_text(original, encoding="utf-8")
            with patch.dict(os.environ, {"LOCALAPPDATA": root, "ROUTER_LOCAL_ONLY": "0", "ROUTER_FREE_CLOUD_ONLY": "1"}):
                self.assertEqual(r.getkey("OPENROUTER_API_KEY"), "fixture-or")
                self.assertEqual(r.getkey("GROQ_API_KEY"), "")
                self.assertEqual(r.getkey("DISCORD_BOT_TOKEN"), "")
                self.assertNotIn("OPENROUTER_API_KEY", os.environ)
                with patch.dict(os.environ, {"ROUTER_GROQ_FREE_CONFIRMED": "1"}):
                    self.assertEqual(r.getkey("GROQ_API_KEY"), "fixture-groq")
                with patch.dict(os.environ, {"ROUTER_PROCESS_ENV_ONLY": "1"}):
                    self.assertEqual(r.getkey("OPENROUTER_API_KEY"), "")
                with patch.dict(os.environ, {"ROUTER_LOCAL_ONLY": "1"}), patch("builtins.open", side_effect=AssertionError("opened settings")):
                    self.assertEqual(r.getkey("OPENROUTER_API_KEY"), "")
                with patch.dict(os.environ, {"ROUTER_FREE_CLOUD_ONLY": "0"}):
                    self.assertEqual(r.getkey("OPENROUTER_API_KEY"), "")
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_openrouter_proof_one_completion_zero_cost(self):
        data = {"id":"gen-fixture", "choices":[{"message":{"content":"OK"}}], "usage":{"cost":0}}
        with patch.object(r, "candidates", return_value=[("openrouter","example/code:free")]), patch.object(r,"getkey",return_value="fixture"), patch.object(r,"live_models",return_value=["example/code:free"]), patch.object(r,"http",return_value=data) as http, patch.object(r,"usage_log"):
            self.assertEqual(r.prove_free_openrouter()["cost_source"], "response.usage.cost")
            self.assertEqual(http.call_count, 1)
            body = http.call_args.args[2]
            self.assertEqual(body["provider"]["max_price"], {"prompt":0,"completion":0,"request":0,"image":0})
            self.assertFalse(body["provider"]["allow_fallbacks"])
            self.assertEqual(os.environ["ROUTER_GROQ_FREE_CONFIRMED"], "0")

    def test_openrouter_missing_cost_is_not_zero(self):
        data = {"choices":[{"message":{"content":"OK"}}], "usage":{}}
        with patch.dict(os.environ, {"ROUTER_LOCAL_ONLY":"0"}), patch.object(r,"getkey",return_value="fixture"), patch.object(r,"live_models",return_value=["example/code:free"]), patch.object(r,"http",return_value=data), patch.object(r,"usage_log") as log:
            with self.assertRaises(SystemExit):
                r._chat("openrouter","example/code:free","s","u",128,"builder",10)
            log.assert_not_called()

    def test_openrouter_nonzero_cost_hard_stops(self):
        data = {"choices":[{"message":{"content":"OK"}}], "usage":{"cost":0.001}}
        with patch.dict(os.environ, {"ROUTER_LOCAL_ONLY":"0"}), patch.object(r,"getkey",return_value="fixture"), patch.object(r,"live_models",return_value=["example/code:free"]), patch.object(r,"http",return_value=data), patch.object(r,"usage_log"):
            with self.assertRaises(SystemExit):
                r._chat("openrouter","example/code:free","s","u",128,"builder",10)

    def test_openrouter_unconfirmed_model_no_request(self):
        with patch.dict(os.environ, {"ROUTER_LOCAL_ONLY":"0"}), patch.object(r,"getkey",return_value="fixture"), patch.object(r,"live_models",return_value=[]), patch.object(r,"http") as http:
            with self.assertRaisesRegex(RuntimeError,"refused"):
                r._chat("openrouter","example/code:free","s","u",128,"builder",10)
            http.assert_not_called()

    def test_ask_uses_router(self):
        with patch.object(r, "complete", return_value=("ollama", "qwen3:8b", "draft")):
            self.assertEqual(ask.do_draft("safe"), ("ollama:qwen3:8b", "draft"))

    def test_free_cloud_provider_restriction_and_zero_pricing(self):
        with patch.dict(os.environ, {"ROUTER_LOCAL_ONLY": "0", "ROUTER_FREE_CLOUD_ONLY": "1", "ROUTER_GROQ_FREE_CONFIRMED": "1"}), patch.object(r, "getkey", return_value="fixture"), patch.object(r, "live_models", side_effect=lambda prov, _: ["openai/gpt-oss-20b"] if prov=="groq" else ["example/code:free"]):
            self.assertEqual(r.candidates("builder"), [("openrouter", "example/code:free"), ("groq", "openai/gpt-oss-20b")])
        r._LIVE.clear()
        data = {"data": [{"id": "example/code:free", "pricing": {"prompt": "0", "completion": "0"}}, {"id": "example/no-price:free"}, {"id": "example/paid:free", "pricing": {"prompt": "0", "completion": "0.1"}}]}
        with patch.object(r, "http", return_value=data):
            self.assertEqual(r.live_models("openrouter", "fixture"), ["example/code:free"])
        r._LIVE.clear()


if __name__ == "__main__":
    unittest.main()
