import tempfile,time,unittest,subprocess,sys
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import create_app
from app.db import Database
from app import auth
from app.local_provider import LocalPaper,LOCAL_ID

FIXTURE="""import sys
print('Done (0.1s)!',flush=True)
for line in sys.stdin:
    command=line.strip()
    if command=='stop':
        print('Saving worlds',flush=True)
        break
    print('Response: '+command,flush=True)
"""
def waitfor(fn):
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        if fn():return
        time.sleep(.025)
    raise AssertionError("timed out")

class LocalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        (root/"paper.jar").touch()
        (root/"eula.txt").write_text("eula=true\n")
        (root/"server.properties").write_text("server-ip=127.0.0.1\nserver-port=25565\nonline-mode=true\nenable-rcon=false\nrcon.password=private\n")
        self.local=LocalPaper(root,sys.executable,"owner@example.test")
        db=Database(root/"test.db")
        with db.transaction() as c:
            for email,role in (("owner@example.test","admin"),("another@example.test","admin"),("user@example.test","user")):
                auth.create_user(c,email=email,password="test-password",role=role)
        self.app=create_app(db.path,self.local)
        self.owner=self.client("owner@example.test")
        self.other=self.client("another@example.test")
        self.user=self.client("user@example.test")
    def client(self,email):
        c=TestClient(self.app,base_url="http://127.0.0.1")
        self.assertEqual(c.post("/api/auth/login",json={"email":email,"password":"test-password"}).status_code,200)
        return c
    def tearDown(self):
        self.local.close()
        for c in (self.owner,self.other,self.user):c.close()
        self.tmp.cleanup()
    def test_access_and_safety(self):
        base="/api/servers/"+LOCAL_ID
        self.assertEqual(self.owner.get("/api/servers").json()[0]["id"],LOCAL_ID)
        for c in (self.user,self.other):
            self.assertEqual(c.get("/api/servers").json(),[])
            self.assertEqual(c.get(base).status_code,404)
            self.assertEqual(c.post(base+"/power",json={"action":"start"}).status_code,404)
            self.assertEqual(c.get(base+"/console").status_code,404)
        self.assertNotIn("private",self.owner.get(base+"/files").text)
        self.assertEqual(self.owner.put(base+"/files/server.properties",json={"content":"server-ip="}).status_code,403)
        self.assertEqual(self.owner.post(base+"/renew",json={"request_id":"test-12345"}).status_code,400)
        (self.local.folder/"server.properties").write_text("server-ip=0.0.0.0")
        with patch("app.local_provider.port_busy",return_value=False):
            self.assertEqual(self.owner.post(base+"/power",json={"action":"start"}).status_code,409)
    def test_process_lifecycle(self):
        base="/api/servers/"+LOCAL_ID
        real_popen=subprocess.Popen
        def launch(args,**kwargs):
            self.assertEqual(args[1:],["-Xms1G","-Xmx2G","-jar","paper.jar","--nogui"])
            self.assertFalse(kwargs["shell"])
            return real_popen([sys.executable,"-u","-c",FIXTURE],**kwargs)
        with patch("app.local_provider.port_busy",return_value=False),patch("app.local_provider.status_ping",return_value={"players":1,"max_players":10}),patch("app.local_provider.subprocess.Popen",side_effect=launch):
            self.assertEqual(self.owner.post(base+"/power",json={"action":"start"}).status_code,200)
            waitfor(lambda:self.local.ready)
            s=self.owner.get(base).json()
            self.assertFalse(s["simulation"]);self.assertEqual(s["state"],"online");self.assertEqual(s["metrics"]["players"],1)
            self.assertEqual(self.owner.post(base+"/console",json={"command":"list"}).status_code,200)
            waitfor(lambda:any("Response: list" in x["message"] for x in self.local.console()))
            self.assertEqual(self.owner.post(base+"/console",json={"command":"list\nstop"}).status_code,422)
            old=self.local.proc
            self.assertEqual(self.owner.post(base+"/power",json={"action":"restart"}).status_code,200)
            waitfor(lambda:self.local.proc is not old and self.local.ready and not self.local.transition)
            self.assertEqual(self.owner.post(base+"/power",json={"action":"stop"}).status_code,200)
            waitfor(lambda:not self.local.running() and not self.local.transition)
            self.assertEqual(self.owner.get(base).json()["state"],"offline")
