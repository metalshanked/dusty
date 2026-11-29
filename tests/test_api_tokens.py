import http.client
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import uvicorn
from dusty.api_tokens import ApiTokens
from dusty.remember import LIFETIME
from server import create_app


class FixtureService:
    def __init__(self, _):
        self.session = None
        self.email = None

    async def start(self): pass
    async def stop(self): pass

    def auth_state(self):
        return {"logged_in": bool(self.session), "code_sent": bool(self.email)}

    async def request_code(self, email, send, region):
        self.email = email

    async def login(self, code):
        self.session = {"email": self.email}
        self.email = None

    def session_for_storage(self):
        return self.session

    async def restore_session(self, session):
        self.session = session

    async def logout(self):
        self.session = self.email = None

    async def devices(self):
        return [{"duid": "fixture", "name": "Saros 20", "model": "roborock.vacuum.a288",
                 "supported": True, "connected": True}]

    async def controller(self, duid):
        return self

    async def status(self):
        return {"state": "charging", "battery": 96}


class TokensTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.start()
        self.addCleanup(self.stop)

    def start(self):
        with patch("robot.RoborockService", FixtureService):
            app = create_app(self.directory)
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.listener]}, daemon=True)
        self.thread.start()
        for _ in range(100):
            if self.server.started: return
            time.sleep(.025)
        self.fail("Fixture server failed to start")

    def stop(self):
        self.server.should_exit = True
        self.thread.join(5)
        self.listener.close()
        self.assertFalse(self.thread.is_alive())

    def call(self, method, path, *, body=None, cookie=None, token=None):
        headers = {"Content-Type": "application/json"}
        if cookie: headers["Cookie"] = cookie
        if token: headers["Authorization"] = "Bearer " + token
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, json.dumps(body) if body is not None else None, headers)
            response = conn.getresponse()
            raw = response.read()
            return response.status, json.loads(raw) if raw else None, response.getheader("Set-Cookie", "").split(";")[0]
        finally:
            conn.close()

    def login(self, email="fixture@example.invalid", remember=True):
        status, _, cookie = self.call("POST", "/api/auth/code", body={"email": email, "send": False})
        self.assertEqual(status, 200)
        self.assertEqual(self.call("GET","/api/settings/tokens",cookie=cookie)[0],403)
        status, _, cookie = self.call("POST", "/api/auth/login", cookie=cookie, body={"code":"fixture","remember":remember})
        self.assertEqual(status, 200)
        return cookie

    def test_status_across_restart_and_revocation(self):
        owner = self.login()
        path = "/api/settings/tokens"
        status, grant, _ = self.call("POST", path, cookie=owner, body={"name":"Morning status"})
        self.assertEqual(status, 201)
        token = grant["token"]
        entries = self.call("GET", path, cookie=owner)[1]
        self.assertEqual(entries[0]["access"], "read")
        self.assertNotIn("token", entries[0])
        for secret in (token.split(".")[1], "fixture@example.invalid"):
            self.assertNotIn(secret.encode(), (self.directory/"api-tokens.sqlite3").read_bytes())
        self.stop()
        self.start()
        self.assertEqual(self.call("GET","/api/devices",token=token)[0],200)
        self.assertEqual(self.call("GET","/api/devices/fixture/status",token=token)[1]["battery"],96)
        self.assertFalse(self.call("GET","/api/auth")[1]["logged_in"])
        self.assertTrue(self.call("GET","/api/auth",cookie=owner)[1]["logged_in"])
        self.assertEqual(self.call("GET","/api/devices")[0],403)
        self.assertEqual(self.call("POST","/api/devices/fixture/action",token=token,body={})[0],403)
        self.assertEqual(self.call("POST",path,token=token,body={"name":"another"})[0],403)
        self.assertEqual(self.call("DELETE",path+"/"+grant["id"],cookie=owner)[0],204)
        self.assertEqual(self.call("GET","/api/devices",token=token)[0],401)

    def test_account_switch_scope_and_logout(self):
        owner = self.login(remember=False)
        path = "/api/settings/tokens"
        token = self.call("POST",path,cookie=owner,body={"name":"Control","access":"control"})[1]["token"]
        # The device action handler validates the body after authorization.
        self.assertEqual(self.call("POST","/api/devices/fixture/action",token=token,body={})[0],400)
        self.assertEqual(self.call("POST","/api/auth/logout",token=token)[0],403)
        self.stop()
        self.start()
        self.assertEqual(self.call("GET","/api/devices",token=token)[0],200)
        new_owner = self.login("owner@example.com")
        self.assertEqual(self.call("GET","/api/devices",token=token)[0],401)
        self.assertEqual(self.call("GET",path,cookie=new_owner)[1],[])
        fresh = self.call("POST",path,cookie=new_owner,body={"name":"Read"})[1]["token"]
        self.assertEqual(self.call("POST","/api/auth/logout",cookie=new_owner)[0],200)
        self.assertEqual(self.call("GET","/api/devices",token=fresh)[0],401)

    def test_expiry_and_wrong_secret(self):
        store = ApiTokens(self.directory)
        with patch("time.time", return_value=1000):
            token = store.create({"email":"fixture@example.invalid"},"test","read")["token"]
            wrong = token[:-1] + ("a" if token[-1] != "a" else "b")
            self.assertIsNone(store.resolve("Bearer "+wrong))
        with patch("time.time", return_value=1000+LIFETIME):
            self.assertIsNone(store.resolve("Bearer "+token))
