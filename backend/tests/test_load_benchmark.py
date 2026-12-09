import asyncio
import threading
import unittest
from unittest.mock import patch

import test_environment
import httpx
import main
from load_benchmark import percentile, summarize


class LoadTests(unittest.IsolatedAsyncioTestCase):
    async def test_admission_rejects_before_worker_and_recovers(self):
        started=threading.Event()
        release=threading.Event()
        def slow(*args,**kwargs):
            started.set()
            if not release.wait(5):
                raise RuntimeError("test timed out")
            return {"ok":True}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app,client=("127.0.0.1",1234)),base_url="http://localhost") as client:
            with patch.object(main,"_IN_FLIGHT",threading.BoundedSemaphore(1)),patch.object(main.gateway,"handle",side_effect=slow):
                first=asyncio.create_task(client.post("/api/ask",json={"prompt":"hello"}))
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait,3))
                    second=await asyncio.wait_for(client.post("/api/ask",json={"prompt":"hello"}),2)
                    self.assertEqual(second.status_code,503)
                    self.assertEqual(second.headers["Retry-After"],"2")
                    health=await asyncio.wait_for(client.get("/healthz"),2)
                    self.assertEqual(health.status_code,200)
                finally:
                    release.set()
                    response=await first
                self.assertEqual(response.status_code,200)
                self.assertEqual((await client.post("/api/ask",json={"prompt":"hello"})).status_code,200)

    async def test_failed_worker_releases_admission(self):
        def fail():
            raise ValueError("test")
        with patch.object(main,"_IN_FLIGHT",threading.BoundedSemaphore(1)):
            with self.assertRaises(ValueError):
                await main.run_inference(fail)
            self.assertEqual(await main.run_inference(lambda:42),42)

    def test_success_and_rejection_latency_are_separate(self):
        self.assertEqual(percentile([1,2,3,4],.95),4)
        self.assertIsNone(percentile([],.5))
        r=summarize([{"status":200,"valid":True,"ms":100},{"status":503,"valid":True,"ms":1},
                     {"status":200,"valid":False,"ms":2}],1.)
        self.assertEqual(r["successful_per_s"],1.)
        self.assertEqual(r["unexpected"],1)
        self.assertEqual(r["success_latency_ms"]["p95"],100)
        self.assertEqual(r["rejection_latency_ms"]["p95"],1)
