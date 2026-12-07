import os
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

# Load settings only after selecting an isolated database and disabling live calls.
storage = tempfile.TemporaryDirectory()
os.environ.update(
    PROMPTPRINT_MOCK="1", OPENAI_API_KEY="", PROMPTPRINT_ACCESS_TOKEN="",
    DB_PATH=os.path.join(storage.name, "test.db"),
)

import benchmark
import cache
import db
import gateway
import main
import zerollm


class ApiTests(unittest.TestCase):
    def setUp(self):
        db.reset()
        self.client = TestClient(main.app, base_url="http://localhost", client=("127.0.0.1", 50000))

    def test_remote_access_denies_all_sensitive_routes(self):
        remote = TestClient(main.app, base_url="http://localhost", client=("192.0.2.10", 50000))
        for route in main.app.routes:
            for method in route.methods:
                with self.subTest(path=route.path, method=method):
                    res = remote.request(method, route.path, headers={"X-Forwarded-For": "127.0.0.1"})
                    self.assertEqual(res.status_code, 403)
        self.assertEqual(remote.get("/%61pi/stats").status_code, 403)

    def test_disallows_cross_origin_host_and_forwarded_loopback(self):
        for headers in (
            {"Origin": "https://outside.example"},
            {"Host": "outside.example"},
            {"X-Forwarded-For": "192.0.2.10"},
            {"Forwarded": "for=127.0.0.1"},
            {"X-Forwarded-Host": "localhost"},
            {"X-Forwarded-Proto": "http"},
        ):
            with self.subTest(headers=headers):
                self.assertEqual(self.client.post("/api/reset", headers=headers).status_code, 403)
        self.assertEqual(self.client.post("/api/reset", headers={"Origin": "http://localhost"}).status_code, 200)

    def test_configured_token_requires_exact_bearer(self):
        remote = TestClient(main.app, client=("192.0.2.10", 50000))
        with patch.object(main, "ACCESS_TOKEN", "test-token"):
            self.assertEqual(self.client.get("/api/stats").status_code, 401)
            self.assertEqual(remote.post("/api/reset", headers={"Authorization": "Bearer wrong"}).status_code, 401)
            self.assertEqual(remote.post("/api/reset", headers={"Authorization": "Bearer test-token"}).status_code, 200)

    def test_logs_exclude_request_text_and_reset_clears_cached_answers(self):
        query = "Correct the spelling: accomodation"
        first = self.client.post("/api/ask", json={"prompt": query})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["promptprint"]["source"], "model")
        self.assertEqual(db.fetch_requests()[0]["prompt"], "")
        self.assertEqual(db.fetch_requests()[0]["reasons"], "[]")
        stats = self.client.get("/api/stats").json()
        self.assertNotIn("prompt", stats["recent"][0])
        self.assertNotIn(query, str(stats))
        with sqlite3.connect(os.environ["DB_PATH"]) as persisted:
            self.assertIsNone(persisted.execute("SELECT name FROM sqlite_master WHERE name='cache'").fetchone())
        self.assertIsNotNone(cache.lookup_exact("demo", query))
        self.assertEqual(self.client.post("/api/reset").status_code, 200)
        self.assertEqual(db.fetch_requests(), [])
        self.assertIsNone(cache.lookup_exact("demo", query))

    def test_reset_clears_legacy_cache_without_reading_it(self):
        with sqlite3.connect(os.environ["DB_PATH"]) as persisted:
            try:
                persisted.execute("CREATE TABLE cache (namespace, norm_key, prompt)")
                persisted.execute("INSERT INTO cache VALUES (?, ?, ?)", ("demo", cache.key("private"), "private"))
                persisted.commit()
                self.assertIsNone(cache.lookup_exact("demo", "private"))
                self.assertEqual(self.client.post("/api/reset").status_code, 200)
                self.assertEqual(persisted.execute("SELECT COUNT(*) FROM cache").fetchone()[0], 0)
            finally:
                persisted.execute("DROP TABLE IF EXISTS cache")

    def test_cache_capacity_evicts_the_oldest_entry(self):
        with patch.object(db, "CACHE_LIMIT", 1):
            cache.store("demo", "old", "first", "nano", 2, 2, None)
            cache.store("demo", "new", "second", "nano", 2, 2, None)
        self.assertIsNone(cache.lookup_exact("demo", "old"))
        self.assertEqual(cache.lookup_exact("demo", "new")["answer"], "second")

    def test_validation_and_error_responses_do_not_echo_input_or_exceptions(self):
        result = self.client.post("/v1/chat/completions", json={"messages": [
            {"role": "user", "content": {"secret": "private input"}},
        ]})
        self.assertEqual(result.status_code, 422)
        self.assertNotIn("private input", result.text)
        with patch.object(gateway, "handle", side_effect=RuntimeError("private provider detail")):
            failed = self.client.post("/api/ask", json={"prompt": "Hi"})
            self.assertEqual(failed.status_code, 500)
            self.assertEqual(failed.json(), {"detail": "Request failed"})
            self.assertEqual(failed.headers["cache-control"], "no-store")

    def test_oversize_body_rejected_before_dispatch(self):
        with patch.object(main, "MAX_BODY_BYTES", 8), patch.object(gateway, "handle") as handle:
            result = self.client.post("/api/ask", content=iter([b"1234", b"56789"]))
        self.assertEqual(result.status_code, 413)
        handle.assert_not_called()

    def test_completion_and_sse(self):
        payload = {"model": "promptprint-auto", "messages": [{"role": "user", "content": "18% of 2,450"}]}
        result = self.client.post("/v1/chat/completions", json=payload)
        self.assertIn("441", result.json()["choices"][0]["message"]["content"])
        self.assertTrue(result.json()["promptprint"]["quality_passed"])
        self.assertEqual(result.headers["cache-control"], "no-store")
        stream = self.client.post("/v1/chat/completions", json={**payload, "stream": True})
        self.assertIn("text/event-stream", stream.headers["content-type"])
        self.assertIn("441", stream.text)
        self.assertIn("data: [DONE]", stream.text)


    def test_browser_authentication_and_cross_site_rejection(self):
        import base64
        auth = "Basic " + base64.b64encode(b"promptprint:test-token").decode()
        with patch.object(main, "ACCESS_TOKEN", "test-token"):
            response = self.client.get("/healthz")
            self.assertEqual(response.status_code, 401)
            self.assertIn("Basic", response.headers["www-authenticate"])
            self.assertEqual(self.client.get("/readyz", headers={"Authorization": auth}).status_code, 200)
            self.assertEqual(self.client.post("/api/reset", headers={
                "Authorization": auth, "Origin": "https://other.example",
                "Sec-Fetch-Site": "cross-site"}).status_code, 401)

    def test_inference_backpressure(self):
        from threading import BoundedSemaphore
        slot = BoundedSemaphore(1)
        slot.acquire()
        with patch.object(main, "_IN_FLIGHT", slot):
            res = self.client.post("/api/ask", json={"prompt": "18% of 2450"})
            self.assertEqual(res.status_code, 503)
            self.assertEqual(res.headers["retry-after"], "2")
            slot.release()
            self.assertEqual(self.client.post("/api/ask", json={"prompt": "18% of 2450"}).status_code, 200)

    def test_model_contract_and_cache_usage(self):
        payload = {"model": "wrong-model", "messages": [{"role": "user", "content": "Correct the spelling: accomodation"}]}
        self.assertEqual(self.client.post("/v1/chat/completions", json=payload).status_code, 422)
        payload["model"] = "promptprint-auto"
        first = self.client.post("/v1/chat/completions", json=payload).json()
        second = self.client.post("/v1/chat/completions", json=payload).json()
        self.assertEqual(first["promptprint"]["route"], "nano")
        self.assertEqual(second["promptprint"]["route"], "cache")
        self.assertEqual(second["usage"]["total_tokens"], 0)
        self.assertTrue(second["promptprint"]["mock"])

    def test_readiness_failure(self):
        with patch.object(db, "ready", return_value=False):
            self.assertEqual(self.client.get("/readyz").status_code, 503)


class RoutingTests(unittest.TestCase):
    def test_compound_requests_go_to_model(self):
        for prompt in (
            "Compare 18% of 2,450 with 20% of 1,900",
            "Convert 5 km to miles and explain the formula",
            "Square root of 25 and 36",
        ):
            with self.subTest(prompt=prompt):
                self.assertIsNone(zerollm.solve(prompt))
        self.assertEqual(zerollm.solve("What is 18% of 2,450?")["answer"], "441")
        self.assertIsNone(zerollm.solve("((99^99)^99)^99"))

    def test_context_disables_local_or_cached_response(self):
        query = "18% of 2,450"
        messages = [{"role": "system", "content": "Answer in French"}, {"role": "user", "content": query}]
        self.assertFalse(cache.cacheable(query, messages)[0])
        self.assertEqual(gateway.handle(messages, log=False)["source"], "model")

    def test_exact_cache_preserves_meaningful_punctuation_and_case(self):
        self.assertNotEqual(cache.key("Explain C++"), cache.key("Explain C"))
        self.assertNotEqual(cache.key("Explain US"), cache.key("Explain us"))

    def test_semantic_lookup_checks_other_candidates_and_preserves_subject(self):
        query = "What is the capital of france?"
        self.assertFalse(cache.entities_compatible(query, "What is the capital of germany?"))
        wanted = {"vector": np.array([0.9, 0.1]), "prompt": "Tell me the capital of france"}
        other = {"vector": np.array([1.0, 0.0]), "prompt": "What is the capital of germany?"}
        with patch.object(db, "cache_vectors", return_value=[other, wanted]):
            hit, _, _ = cache.lookup_semantic("demo", query, np.array([1.0, 0.0]))
        self.assertIs(hit, wanted)

    def test_failed_final_quality_check_is_visible_and_not_cached(self):
        prompt = "Write a Python function square(x)"
        response = {"text": "", "model": "fixture", "prompt_tokens": 1, "completion_tokens": 0,
                    "latency_ms": 0, "finish_reason": "length"}
        with patch.object(gateway.llm, "chat", side_effect=lambda tier, _: {**response, "tier": tier}):
            result = gateway.handle([{"role": "user", "content": prompt}], org="quality", log=False)
        self.assertFalse(result["quality_passed"])
        self.assertIsNone(cache.lookup_exact("quality", prompt))


class BenchmarkTests(unittest.TestCase):
    def test_code_is_unscored_and_never_runs(self):
        marker = os.path.join(storage.name, "unexpected-file")
        source = f"open({marker!r}, 'w').close()"
        self.assertIsNone(benchmark.score({"check": {"type": "pytest"}}, source))
        self.assertFalse(os.path.exists(marker))

    def test_judge_only_scores_valid_structured_output(self):
        for output, expected in [('{"score": 0.5}', 0.5), ("incorrect", None),
                                 ('{"score": true}', None), ('{"score": 1.5}', None),
                                 ("The answer missed 1 requirement.", None)]:
            with self.subTest(output=output), patch.object(
                benchmark.llm, "chat", return_value={"text": output, "prompt_tokens": 1, "completion_tokens": 1},
            ):
                score, _ = benchmark._judge("prompt", "reference", "candidate")
                self.assertEqual(score, expected)

    def test_unscored_cases_and_zero_validation_are_not_quality_results(self):
        unscored = {"base_score": None, "pp_score": None, "base_energy_wh": 0.6, "pp_energy_wh": 0.2}
        failure = {"base_score": 1.0, "pp_score": 0.0, "base_energy_wh": 0.4, "pp_energy_wh": 0.1}
        metrics = {"base_cost": 0.0, "pp_cost": 0.0, "base_generations": 1,
                   "pp_generations": 1, "route": "full", "category": "complex",
                   "base_latency_ms": 1, "pp_latency_ms": 1, "escalated": False, "judge_cost": 0.0}
        summary = benchmark.summarize([{**metrics, **row} for row in (unscored, failure)])
        self.assertEqual(summary["unscored"], 1)
        self.assertEqual(summary["eva_baseline_wh"], 0.4)
        self.assertIsNone(summary["eva_promptprint_wh"])
        self.assertIsNone(summary["eva_reduction_pct"])

    def test_concurrent_start_is_rejected(self):
        done = threading.Event()
        with patch.object(benchmark, "_run_workload", side_effect=lambda _: done.wait(3)):
            self.assertTrue(benchmark.start())
            try:
                self.assertFalse(benchmark.start())
            finally:
                done.set()
                with benchmark._run_lock:
                    pass
        self.assertFalse(benchmark.status()["running"])
