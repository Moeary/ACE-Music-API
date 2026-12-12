"""Exercise the gateway without loading model weights, a compiler or a GPU."""

from __future__ import annotations

import json
import secrets
import unittest

import httpx
from fastapi.testclient import TestClient

from ace_api.engine import Settings
from ace_api.gateway import create_app

ID = "1234567890abcdef" * 2
URL = "/v1/jobs/" + ID


class FakeEngine:
    def __init__(self):
        self.settings = Settings.create("ascend", "graph", "weights", "data")
        self.state = "ready"
        self.snapshot = {}
        self.data = {
            "id": ID,
            "options": {"music": True},
            "status": "complete",
            "song": {"title": "Trio"},
        }
        self.calls = []
        self.client = None
        self.score = True

    async def start(self):
        self.client = httpx.AsyncClient(
            base_url="http://127.0.0.1:1000",
            trust_env=False,
            transport=httpx.MockTransport(self.upstream),
        )

    async def stop(self):
        await self.client.aclose()

    async def upstream(self, req):
        self.calls.append(req)
        path = req.url.path
        if path == "/":
            return httpx.Response(200, html='<head></head><div class="top-right"></div>')
        if path == "/api/info":
            return httpx.Response(200, json={"queued": [], "private_path": "/home/hidden"})
        if path == "/api/sessions":
            if req.method == "GET":
                return httpx.Response(200, json={"sessions": [self.data], "more": False})
            return httpx.Response(200, json={**self.data, "batch": [ID]})
        if path.endswith("/events"):
            cursor = int(req.url.params["since"])
            if self.score and cursor == 0:
                events = [{"event": "abc", "text": "partial", "seq": i} for i in range(1, 257)]
            elif self.score and cursor == 256:
                events = [{"event": "abc", "text": "X:1\nK:C\nCDEF|", "seq": 257}]
            else:
                events = []
            return httpx.Response(200, json={"events": events, "status": self.data["status"]})
        if path.endswith("/flac"):
            return httpx.Response(
                200,
                stream=httpx.ByteStream(b"fLaC" + bytes(128)),
                headers={"Content-Type": "audio/flac", "set-cookie": "bad=forbidden"},
            )
        return httpx.Response(200, json=self.data)


class TestApp(unittest.TestCase):
    def setUp(self):
        self.engine = FakeEngine()
        self.token = secrets.token_hex(32)
        self.headers = {"authorization": "Bearer " + self.token}
        self.c = TestClient(create_app(self.engine, self.token), base_url="http://127.0.0.1:23765")
        self.c.__enter__()
        self.addCleanup(self.c.__exit__, None, None, None)

    def test_health_and_info(self):
        self.assertTrue(self.c.get("/health").json()["ready"])
        self.assertEqual(self.c.get("/v1/info").status_code, 401)
        r = self.c.get("/v1/info", headers=self.headers)
        self.assertEqual(r.json()["device"], "npu:0")
        self.assertNotIn("private_path", r.json())
        self.assertNotIn("authorization", self.engine.calls[-1].headers)

    def test_login_and_logout(self):
        self.assertEqual(self.c.get("/").url.path, "/login")
        self.c.post("/login", data={"token": "wrong"})
        self.assertEqual(self.c.get("/api/info").status_code, 401)
        r = self.c.post(
            "/login", data={"token": self.token}, headers={"Origin": "http://127.0.0.1:23765"}
        )
        self.assertIn("ace-api", r.text)
        self.assertEqual(r.headers["referrer-policy"], "same-origin")
        self.assertNotIn(self.token, r.text)
        self.assertNotIn("cookie", self.engine.calls[-1].headers)
        self.assertIn("httponly", r.history[0].headers["set-cookie"].lower())
        self.assertIn("本地 API", self.c.get("/docs").text)
        self.c.post("/logout")
        self.assertEqual(self.c.get("/api/info").status_code, 401)

    def test_origin_and_host(self):
        for origin in ["null", "https://example.net", "http://127.0.0.1:9999"]:
            self.assertEqual(
                self.c.post(
                    "/login", data={"token": self.token}, headers={"Origin": origin}
                ).status_code,
                403,
            )
        self.assertEqual(self.c.get("/health", headers={"host": "example.net"}).status_code, 421)
        self.assertEqual(self.c.post("/login", content=b"a" * 4097).status_code, 413)
        self.assertEqual(self.c.get("/v1/info?token=" + self.token).status_code, 401)

    def test_missing_or_unsafe_routes(self):
        for path in ("shutdown", "profile", "settings", "model/initialize", "cover/setup", "desktop"):
            self.assertEqual(
                self.c.post("/api/" + path, headers=self.headers, json={}).status_code, 404
            )
        self.assertEqual(self.c.get("/v1/jobs/bad", headers=self.headers).status_code, 422)
        self.assertEqual(len(self.engine.calls), 0)

    def test_submit_and_control(self):
        r = self.c.post(
            "/v1/generate",
            headers=self.headers,
            json={"caption": "  Trio  ", "seed": 1, "duration": 8, "sampling": {"plan": {"top_k": 20}}},
        )
        self.assertEqual(r.status_code, 202)
        self.assertEqual(r.json()["links"]["self"], URL)
        self.assertEqual(r.headers["location"], URL)
        payload = json.loads(self.engine.calls[-1].content)
        self.assertEqual(payload["caption"], "Trio")
        self.assertEqual(payload["sampling"]["plan"], {"top_k": 20})
        self.assertNotIn("steps", payload)
        for action in ("pause", "resume", "cancel"):
            self.assertEqual(self.c.post(URL + "/" + action, headers=self.headers).status_code, 200)
        self.assertTrue(self.engine.calls[-1].url.path.endswith("/stop"))
        self.assertEqual(
            self.c.post(URL + "/retake", json={"seconds": 4}, headers=self.headers).status_code, 202
        )
        self.assertEqual(self.c.post(URL + "/retake", json={}, headers=self.headers).status_code, 422)

    def test_input_constraints(self):
        for patch in (
            {"duration": -1},
            {"duration": 601},
            {"duration": 30, "max_duration": 29},
            {"abc": False, "music": False},
            {"caption": "  "},
            {"batch": 9},
            {"lyrics": 7},
            {"seed": True},
            {"sampling": {"music": {"top_p": 0}}},
            {"file": "unsafe"},
            {"workspace": "../"},
            {"concurrency": 2},
        ):
            with self.subTest(patch=patch):
                r = self.c.post("/v1/generate", headers=self.headers, json={"caption": "X", **patch})
                self.assertEqual(r.status_code, 422, r.text[:80])
        self.engine.state = "warming"
        self.assertEqual(
            self.c.post("/v1/generate", headers=self.headers, json={"caption": "X"}).status_code, 503
        )

    def test_audio_and_score(self):
        self.engine.data["status"] = "running"
        self.assertEqual(self.c.get(URL + "/result", headers=self.headers).status_code, 409)
        self.engine.data["status"] = "complete"
        r = self.c.get(URL + "/result", headers=self.headers)
        self.assertTrue(r.content.startswith(b"fLaC"))
        self.assertNotIn("set-cookie", r.headers)
        self.assertIn(ID + ".flac", r.headers["content-disposition"])
        self.assertEqual(self.c.get(URL + "/score", headers=self.headers).text, "X:1\nK:C\nCDEF|")
        self.engine.score = False
        self.assertEqual(self.c.get(URL + "/score", headers=self.headers).status_code, 404)

    def test_events_and_paging(self):
        r = self.c.get(URL + "/events?stream=true", headers=self.headers)
        self.assertEqual(r.text.count("id: "), 257)
        self.assertIn("event: end", r.text)
        self.assertIn("text/event-stream", r.headers["content-type"])
        self.assertEqual(
            self.c.get(URL + "/events?since=256", headers=self.headers).json()["events"][0]["seq"], 257
        )
        self.assertEqual(
            self.c.get("/v1/jobs?offset=20&q=trio", headers=self.headers).json()["sessions"][0]["id"],
            ID,
        )
        self.assertEqual(self.engine.calls[-1].url.params["q"], "trio")

    def test_editor_contract(self):
        r = self.c.post(
            "/api/sessions",
            json={"caption": "X", "batch": "2", "concurrency": "1"},
            headers=self.headers,
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            self.c.post("/api/sessions", json={"concurrency": 4}, headers=self.headers).status_code, 422
        )
        self.assertEqual(self.c.get("/openapi.json", headers=self.headers).status_code, 200)
        self.assertEqual(self.c.get("/_ace/editor.js", headers=self.headers).status_code, 200)
        self.assertIn("TimeDomain", self.c.get("/license").text)
