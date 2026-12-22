"""HTTP integration tests; launches real isolated preview worker processes."""
import json
import os
import subprocess
import sys
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

class LifecycleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "preview.controller"],
            env={**os.environ, "HOST": "127.0.0.1", "PORT": "0", "SEED_DEMO": "0"},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        import select
        if not select.select([cls.proc.stdout], [], [], 15)[0]:
            cls.proc.kill()
            cls.proc.wait()
            raise RuntimeError("controller did not report readiness")
        line = cls.proc.stdout.readline().strip()
        if not line.startswith("Listening on "):
            cls.proc.kill()
            cls.proc.wait()
            raise RuntimeError(line)
        cls.base = "http://127.0.0.1:" + line.rsplit(":", 1)[1]

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=15)
        cls.proc.stdout.close()

    def http(self, path, data=None, expected=200, content_type="application/json"):
        req = Request(self.base + path)
        if data is not None:
            req = Request(self.base + path, data=json.dumps(data).encode(),
                          headers={"Content-Type": content_type})
        try:
            response = urlopen(req, timeout=10)
        except HTTPError as ex:
            response = ex
        with response:
            self.assertEqual(response.code, expected)
            if "application/json" in response.headers["Content-Type"]:
                return json.load(response)
            return response.read().decode()

    def event(self, action, pr, sha=None, expected=200):
        return self.http("/api/events", {"action": action, "pr": pr, "sha": sha}, expected)

    def test_a_full_lifecycle(self):
        self.assertEqual(self.http("/health")["status"], "ok")
        first = self.event("opened", 11, "abcdef1", expected=201)
        self.assertEqual(first["url"], "/preview/11")
        self.assertIn("abcdef1", self.http(first["url"]))
        self.assertIn("11", self.http("/"))
        again = self.event("opened", 11, "abcdef1")
        self.assertEqual(again["worker"], first["worker"])
        other = self.event("opened", 12, "1234567", expected=201)
        self.assertNotEqual(other["worker"], first["worker"])
        self.assertIn("1234567", self.http(other["url"]))
        updated = self.event("synchronize", 11, "abcdef2")
        self.assertEqual(updated["url"], first["url"])
        self.assertNotEqual(updated["worker"], first["worker"])
        with self.assertRaises(ProcessLookupError):
            os.kill(first["worker"], 0)
        self.assertIn("abcdef2", self.http(updated["url"]))
        self.assertIn("1234567", self.http(other["url"]))
        self.assertEqual(self.event("closed", 11)["status"], "closed")
        with self.assertRaises(ProcessLookupError):
            os.kill(updated["worker"], 0)
        self.assertEqual(self.http(first["url"], expected=404)["error"], "preview not found")
        self.assertEqual(self.event("closed", 11)["status"], "absent")
        self.assertEqual(len(self.http("/api/previews")["previews"]), 1)
        self.event("closed", 12)
        self.assertEqual(self.http("/api/previews")["previews"], [])
    def test_invalid_events(self):
        for payload in (
            {"action": "opened", "pr": -1, "sha": "abcdef1"},
            {"action": "opened", "pr": True, "sha": "abcdef1"},
            {"action": "opened", "pr": "1", "sha": "abcdef1"},
            {"action": "opened", "pr": 4, "sha": "../../etc"},
            {"action": "shell", "pr": 4, "sha": "abcdef1"},
        ):
            self.http("/api/events", payload, 400)
        self.http("/api/events", {"action": "opened", "pr": 4, "sha": "abcdef1"},
                  415, "text/plain")
        self.http("/preview/999", expected=404)

if __name__ == "__main__":
    unittest.main()
