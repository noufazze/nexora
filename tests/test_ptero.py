import unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from app.main import create_app
from app.ptero_provider import PteroManager,file_path
from app.db import Database
from app import auth
from fastapi import HTTPException

class PteroTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.calls=[];self.offline=False;self.command=None;self.state="running"
        self.manager=PteroManager("http://127.0.0.1:8081","secret-fixture","owner@local.test",["aabbccdd"],transport=httpx.MockTransport(self.upstream))
        self.sid=next(iter(self.manager.servers))
        path=Path(self.tmp.name)/"test.db";db=Database(path)
        with db.transaction() as c:
            auth.create_user(c,email="owner@local.test",password="test-password",role="admin")
            auth.create_user(c,email="other@local.test",password="test-password",role="admin")
        self.app=create_app(path,ptero_provider=self.manager)
        self.owner=self.login("owner@local.test");self.other=self.login("other@local.test")
    def login(self,email):
        c=TestClient(self.app,base_url="http://127.0.0.1");self.assertEqual(c.post("/api/auth/login",json={"email":email,"password":"test-password"}).status_code,200);return c
    def tearDown(self):
        self.owner.close();self.other.close();self.manager.close();self.tmp.cleanup()
    def upstream(self,r):
        self.assertEqual(r.headers["Authorization"],"Bearer secret-fixture")
        p=r.url.path;self.calls.append((r.method,p))
        if self.offline:return httpx.Response(502,json={"message":"secret-fixture"})
        if p.endswith("/resources"):return httpx.Response(200,json={"attributes":{"current_state":self.state,"resources":{"memory_bytes":1073741824,"cpu_absolute":125,"disk_bytes":1073741824}}})
        if p.endswith("/aabbccdd"):return httpx.Response(200,json={"attributes":{"name":"Test Container","limits":{"memory":2048,"cpu":200,"disk":10240},"relationships":{"allocations":{"data":[{"attributes":{"ip":"127.0.0.1","port":25566,"is_default":True}}]}}}})
        if p.endswith("/power"):self.state="offline" if json.loads(r.content)["signal"]=="stop" else "running";return httpx.Response(204)
        if p.endswith("/command"):self.command=json.loads(r.content)["command"];return httpx.Response(204)
        if p.endswith("/files/list"):return httpx.Response(200,json={"data":[{"attributes":{"name":"server.properties","size":10,"is_file":True,"is_editable":True}}]})
        if p.endswith("/files/contents"):return httpx.Response(200,text="motd=test")
        if p.endswith("/files/write"):self.assertEqual(r.content,b"motd=new");return httpx.Response(204)
        if p.endswith("/backups"):
            return httpx.Response(200,json={"attributes":{"uuid":"backup-id","name":"demo"}} if r.method=="POST" else {"data":[{"attributes":{"uuid":"backup-id","name":"demo","is_successful":True}}]})
        if p.endswith("/schedules"):return httpx.Response(200,json={"data":[{"attributes":{"id":1,"name":"Daily","is_active":True}}]})
        return httpx.Response(404)
    def test_owner_power_console_files_backups(self):
        base="/api/servers/"+self.sid
        self.assertEqual(self.owner.get("/api/servers").json()[0]["id"],self.sid)
        a=self.owner.get(base).json();self.assertEqual(a["metrics"]["cpu"],125);self.assertEqual(a["metrics"]["ram_gb"],1);self.assertEqual(a["address"],"127.0.0.1:25566")
        self.assertNotIn("secret-fixture",str(a))
        self.assertEqual(self.owner.post(base+"/power",json={"action":"stop"}).json()["state"],"offline")
        self.assertEqual(self.owner.post(base+"/console",json={"command":"list"}).status_code,200);self.assertEqual(self.command,"list")
        self.assertIn("PTERO_WINGS_ORIGIN",self.owner.get(base+"/console").text)
        self.assertEqual(self.owner.get(base+"/ptero/files").json()[0]["name"],"server.properties")
        self.assertEqual(self.owner.get(base+"/ptero/file",params={"path":"/server.properties"}).json()["content"],"motd=test")
        self.assertEqual(self.owner.put(base+"/ptero/file",json={"path":"/server.properties","content":"motd=new"}).status_code,200)
        self.assertEqual(self.owner.get(base+"/ptero/file",params={"path":"/../outside"}).status_code,422)
        self.assertEqual(self.owner.post(base+"/ptero/backups",json={"name":"demo"}).json()["uuid"],"backup-id")
        self.assertEqual(self.owner.get(base+"/ptero/backups").json()[0]["name"],"demo")
        self.assertEqual(self.owner.get(base+"/ptero/schedules").json()[0]["name"],"Daily")
    def test_isolation_and_failure(self):
        base="/api/servers/"+self.sid
        self.assertEqual(self.other.get("/api/servers").json(),[])
        self.assertEqual(self.other.get(base).status_code,404)
        self.assertEqual(self.other.post(base+"/power",json={"action":"start"}).status_code,404)
        self.assertEqual(self.other.get(base+"/ptero/files").status_code,404)
        self.assertEqual(self.other.post(base+"/ptero/backups",json={"name":"test"}).status_code,404)
        self.assertEqual(self.calls,[])
        self.offline=True;res=self.owner.get(base).json();self.assertEqual(res["state"],"unavailable");self.assertNotIn("secret-fixture",str(res))
    def test_url_validation(self):
        for url in ("http://example.com","https://user:pass@example.com","https://example.com/path"):
            with self.assertRaises(ValueError):PteroManager(url,"x","owner@local.test",["aabbccdd"])
        with self.assertRaises(HTTPException):file_path("/../secret")
