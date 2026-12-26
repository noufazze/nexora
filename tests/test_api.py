import tempfile
import unittest
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from app.main import create_app

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"test.db"
        self.client=TestClient(create_app(self.path),base_url="http://127.0.0.1")
        self.client.post("/api/auth/register",json={"email":"test@example.test","password":"secure-test-password"})
    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()
    def post(self,url,data=None):
        return self.client.post("/api"+url,json=data)
    def order(self):
        response=self.post("/orders",{"plan_id":"pro","name":"Survival"})
        self.assertEqual(response.status_code,201)
        return response.json()["id"]
    def server(self):
        r=self.post(f"/orders/{self.order()}/simulate")
        self.assertEqual(r.status_code,200)
        return r.json()
    def test_catalog_and_ui(self):
        self.assertEqual(len(self.client.get("/api/catalog").json()["plans"]),3)
        self.assertIn("NEXORA",self.client.get("/").text)
        self.assertEqual(self.client.get("/assets/app.js").status_code,200)
    def test_idempotent_concurrent_provision(self):
        oid=self.order()
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:self.post(f"/orders/{oid}/simulate").json(),range(4)))
        self.assertEqual(len({r["id"] for r in results}),1)
        self.assertEqual(len(self.client.get("/api/servers").json()),1)
        self.assertEqual(self.client.get("/api/stats").json()["simulated_total"],449)
    def test_power_and_console(self):
        sid=self.server()["id"]
        self.assertEqual(self.post(f"/servers/{sid}/power",{"action":"stop"}).json()["state"],"offline")
        self.assertEqual(self.post(f"/servers/{sid}/console",{"command":"list"}).status_code,409)
        self.assertEqual(self.post(f"/servers/{sid}/power",{"action":"start"}).json()["state"],"online")
        self.assertIn("0/20",self.post(f"/servers/{sid}/console",{"command":"list"}).json()["message"])
        self.assertGreaterEqual(len(self.client.get(f"/api/servers/{sid}/console").json()),4)
    def test_files_persist(self):
        sid=self.server()["id"]
        url=f"/api/servers/{sid}/files/server.properties"
        self.assertEqual(self.client.put(url,json={"content":"motd=Test"}).status_code,200)
        with TestClient(create_app(self.path),base_url="http://127.0.0.1") as other:
            other.post("/api/auth/login",json={"email":"test@example.test","password":"secure-test-password"})
            self.assertEqual(other.get(f"/api/servers/{sid}/files").json()[0]["content"],"motd=Test")
        self.assertEqual(self.client.put(f"/api/servers/{sid}/files/unknown",json={"content":"x"}).status_code,404)
    def test_cancel(self):
        oid=self.order()
        self.assertEqual(self.post(f"/orders/{oid}/cancel").status_code,200)
        self.assertEqual(self.post(f"/orders/{oid}/simulate").status_code,409)
    def test_renew_idempotent(self):
        s=self.server();sid=s["id"];data={"request_id":"test-renewal"}
        a=self.post(f"/servers/{sid}/renew",data).json()
        b=self.post(f"/servers/{sid}/renew",data).json()
        self.assertEqual(a["expires_at"],b["expires_at"])
        self.assertEqual((datetime.fromisoformat(a["expires_at"])-datetime.fromisoformat(s["expires_at"])).days,30)
        self.assertEqual(self.client.get("/api/stats").json()["simulated_total"],898)
    def test_invalid_and_cross_origin(self):
        self.assertEqual(self.post("/orders",{"plan_id":"pro","name":" "}).status_code,422)
        self.assertEqual(self.post("/orders",{"plan_id":"nope","name":"x"}).status_code,404)
        self.assertEqual(self.client.post("/api/orders",headers={"Origin":"https://other.test"},json={"plan_id":"pro","name":"x"}).status_code,403)
        self.assertEqual(self.client.get("/api/catalog",headers={"Host":"evil.test"}).status_code,403)

if __name__=="__main__": unittest.main()
