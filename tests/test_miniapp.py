import asyncio
import hashlib
import hmac
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import auth
from app.db import Database
from app.main import create_app
from bot_menu import Menu, ACCEPT_EULA, CANCEL

TOKEN = "123456:synthetic-test-token"
ORIGIN = "https://mini.example.test"

def signed(tg, age=0, nonce="test"):
    data = {"auth_date": str(int(time.time())-age), "user":json.dumps({"id":tg}), "query_id":nonce}
    check = "\n".join(f"{k}={v}" for k,v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret,check.encode(),hashlib.sha256).hexdigest()
    return urlencode(data)

class MiniApp(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ, {"BOT_TOKEN":TOKEN,"NEXORA_MINIAPP_ORIGIN":ORIGIN,"NEXORA_TEST_TG_ID":"123"},clear=True)
        self.env.start()
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"test.db"
        self.app=create_app(self.path)
        with Database(self.path).transaction() as c:
            self.uid=auth.create_user(c,email="owner@example.test",telegram_id=123)
            self.uid2=auth.create_user(c,email="other@example.test",telegram_id=234)
        self.client=TestClient(self.app,base_url=ORIGIN,headers={"origin":ORIGIN})
    def tearDown(self):
        self.client.close();self.tmp.cleanup();self.env.stop()
    def login(self, raw, client=None):
        return (client or self.client).post("/api/auth/miniapp",json={"init_data":raw})
    def test_linked_login_and_isolation(self):
        raw=signed(123)
        r=self.login(raw)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["id"],self.uid)
        self.assertIn("Secure",r.headers["set-cookie"])
        self.assertIn("HttpOnly",r.headers["set-cookie"])
        self.assertEqual(self.login(raw).status_code,200)
        o=self.client.post("/api/orders",json={"plan_id":"start","name":"Lab"}).json()
        s=self.client.post("/api/orders/"+o["id"]+"/simulate").json()
        with TestClient(self.app,base_url=ORIGIN,headers={"origin":ORIGIN}) as other:
            self.assertEqual(self.login(raw,other).status_code,409)
            self.assertEqual(self.login(signed(234),other).status_code,403)
            # Simulate the operator changing the configured test account.
            with patch.dict(os.environ, {"NEXORA_TEST_TG_ID":"234"}):
                self.assertEqual(self.login(signed(234),other).json()["id"],self.uid2)
                self.assertEqual(other.get("/api/servers").json(),[])
                self.assertEqual(other.get("/api/servers/"+s["id"]).status_code,404)
                self.assertEqual(other.post("/api/servers/"+s["id"]+"/power",json={"action":"stop"}).status_code,404)
                self.assertEqual(self.client.get("/api/servers").status_code,403)
    def test_invalid_expired_unlinked_cross_origin(self):
        self.assertEqual(self.login(signed(123).replace("123","234")).status_code,401)
        self.assertEqual(self.login(signed(123,age=400)).status_code,401)
        self.assertEqual(self.login(signed(999)).status_code,403)
        with patch.dict(os.environ, {"NEXORA_TEST_TG_ID":"999"}):
            self.assertEqual(self.login(signed(999)).status_code,409)
        self.assertEqual(self.login(signed(123)+"&auth_date=1").status_code,401)
        self.assertEqual(self.client.post("/api/auth/miniapp",json={"init_data":signed(123)},headers={"origin":"https://evil.test"}).status_code,403)
        with TestClient(self.app,base_url="http://127.0.0.1") as local:
            self.assertEqual(local.post("/api/auth/miniapp",json={"init_data":signed(123)}).status_code,403)
            self.assertEqual(local.get("/mini").status_code,200)
        with TestClient(self.app,base_url="https://evil.test") as other:
            self.assertEqual(other.get("/").status_code,403)
    def test_default_local_only(self):
        os.environ.pop("NEXORA_MINIAPP_ORIGIN")
        self.assertEqual(self.client.get("/").status_code,403)

class BotEula(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_accept_cancel_then_start(self):
        calls=[];accepted=False
        async def api(tg,path,method,data):
            nonlocal accepted
            calls.append((path,method,data))
            if path.endswith("/power"):
                return {"eula_required":True} if not accepted else {"simulation":False}
            if path.endswith("/eula"):
                accepted=True
                return {"saved":True}
            if path.endswith("/srv"):
                return {"name":"Lab","metrics":{},"plan":{},"simulation":False,"provider":"pterodactyl","state":"offline","version":"Paper","address":"localhost"}
            raise AssertionError(path)
        async def noop(*args): pass
        menu=Menu(api,noop,noop)
        def select():
            st=menu.state(123);st.page="server";st.selected="srv"
        select()
        screen=await menu.handle(123,"▶ Запуск")
        self.assertIn([ACCEPT_EULA],screen.rows)
        self.assertFalse(accepted)
        await menu.handle(123,CANCEL)
        self.assertFalse(accepted)
        select()
        await menu.handle(123,"▶ Запуск")
        await menu.handle(123,ACCEPT_EULA)
        self.assertTrue(accepted)
        self.assertEqual(sum(path.endswith("/eula") for path,_,_ in calls),1)
        screen=await menu.handle(123,"▶ Запуск")
        self.assertNotIn([ACCEPT_EULA],screen.rows)
if __name__=="__main__":unittest.main()
