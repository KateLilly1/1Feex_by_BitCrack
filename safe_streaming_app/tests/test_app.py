import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as app_module


class AppTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        app_module.DB_PATH = Path(cls.tmpdir.name) / "test.db"
        app_module.UPLOAD_DIR = Path(cls.tmpdir.name) / "uploads"
        app_module.UPLOAD_DIR.mkdir(exist_ok=True)
        app_module.db = app_module.AppDB(app_module.DB_PATH)

        cls.server = app_module.ThreadingHTTPServer(("127.0.0.1", 5051), app_module.Handler)
        app_module.db.init()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmpdir.cleanup()

    def request_json(self, method, path, data=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body = json.dumps(data or {}).encode("utf-8")
        req = Request(f"http://127.0.0.1:5051{path}", data=body, headers=headers, method=method)
        with urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_end_to_end(self):
        status, _ = self.request_json(
            "POST",
            "/api/register",
            {"email": "demo@example.com", "password": "pass", "age_verified": True},
        )
        self.assertEqual(status, 201)

        status, payload = self.request_json(
            "POST", "/api/login", {"email": "demo@example.com", "password": "pass"}
        )
        self.assertEqual(status, 200)
        token = payload["access_token"]

        status, created = self.request_json(
            "POST",
            "/api/videos",
            {"title": "Demo", "description": "d", "tags": "demo", "content": "fake"},
            token=token,
        )
        self.assertEqual(status, 201)

        with urlopen("http://127.0.0.1:5051/api/search?q=Demo") as resp:
            self.assertEqual(resp.status, 200)
            results = json.loads(resp.read().decode("utf-8"))["results"]
            self.assertGreaterEqual(len(results), 1)

        status, flagged = self.request_json(
            "POST",
            "/api/moderation/flag",
            {"video_id": created["video_id"], "reason": "test"},
            token=token,
        )
        self.assertEqual(status, 201)
        self.assertEqual(flagged["message"], "flag submitted")


if __name__ == "__main__":
    unittest.main()
