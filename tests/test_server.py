import json
import os
import pathlib
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer

os.environ.update(
    DASHBOARD_API_TOKEN="test-token",
    DASHBOARD_TITLE="Zug & <Wetter>",
)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import server  # noqa: E402


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.run_x11 = lambda args: server.subprocess.CompletedProcess(args, 1, "", "")
        cls.httpd = HTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def request(self, path, data=None, headers=None):
        body = None if data is None else json.dumps(data).encode()
        req = urllib.request.Request(self.base + path, data=body, headers=headers or {})
        try:
            with urllib.request.urlopen(req) as res:
                return res.status, res.read().decode()
        except urllib.error.HTTPError as err:
            with err:
                return err.code, err.read().decode()

    def post(self, path, data, token="test-token"):
        return self.request(path, data, {"Authorization": f"Bearer {token}"})

    def test_page_is_rendered_and_escaped(self):
        status, page = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("<title>Zug &amp; &lt;Wetter&gt;</title>", page)
        self.assertNotIn("__", page)

    def test_board_without_data(self):
        self.assertEqual(json.loads(self.request("/api/board")[1]), {"trains": None, "weather": None})

    def test_icons(self):
        self.assertEqual(self.request("/icons/rain.svg")[0], 200)
        self.assertEqual(self.request("/icons/../server.py")[0], 404)

    def test_token_is_required(self):
        self.assertEqual(self.request("/api/status")[0], 401)
        self.assertEqual(self.post("/api/url", {"url": "dashboard"}, token="wrong")[0], 401)

    def test_foreign_origin_is_refused(self):
        headers = {"Authorization": "Bearer test-token", "Origin": "https://evil.example"}
        self.assertEqual(self.request("/api/status", headers=headers)[0], 403)

    def test_url_switching(self):
        self.assertEqual(self.post("/api/url", {"url": "file:///etc/passwd"})[0], 400)
        self.assertEqual(self.post("/api/url", {"url": "https://example.org/"})[0], 200)
        self.assertEqual(
            json.loads(self.request("/api/kiosk-state")[1]),
            {"mode": "custom", "custom_url": "https://example.org/"},
        )
        self.assertEqual(self.post("/api/url", {"url": "dashboard"})[0], 200)
        self.assertEqual(json.loads(self.request("/api/kiosk-state")[1])["mode"], "dashboard")

    def test_power_needs_post(self):
        self.assertEqual(self.request("/api/power/off")[0], 405)


if __name__ == "__main__":
    unittest.main()
