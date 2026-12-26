import tempfile,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import create_app
from app import auth
from app.db import Database
class Accounts(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"test.db"
        self.db=Database(self.path)
        self.app=create_app(self.path)
        self.a=self.client()
        self.b=self.client()
        self.admin=self.client()
        self.u=self.register(self.a,"a@example.test")
        self.v=self.register(self.b,"b@example.test",self.u["refcode"])
        with self.db.transaction() as c:auth.create_user(c,email="admin@example.test",password="safe-test-pass",role="admin")
        self.admin.post("/api/auth/login",json={"email":"admin@example.test","password":"safe-test-pass"})
    def tearDown(self):
        for x in (self.a,self.b,self.admin):x.close()
        self.tmp.cleanup()
    def client(self):return TestClient(self.app,base_url="http://127.0.0.1")
    def register(self,client,email,ref=""):
        r=client.post("/api/auth/register",json={"email":email,"password":"safe-test-pass","ref":ref})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()
    def order(self,client,promo=""):
        r=client.post("/api/orders",json={"plan_id":"pro","name":"Test","promo":promo})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()
    def test_access_isolation(self):
        o=self.order(self.a)
        self.assertEqual(self.b.get("/api/orders/"+o["id"]).status_code,404)
        self.assertEqual(self.b.post("/api/orders/"+o["id"]+"/simulate").status_code,404)
        s=self.a.post("/api/orders/"+o["id"]+"/simulate").json()
        self.assertEqual(self.b.get("/api/servers/"+s["id"]).status_code,404)
        self.assertEqual(self.b.get("/api/servers/"+s["id"]+"/files").status_code,404)
        self.assertEqual(self.b.get("/api/servers").json(),[])
        self.assertEqual(self.b.get("/api/admin").status_code,403)
        anonymous=self.client()
        self.assertEqual(anonymous.get("/api/orders").status_code,401)
        anonymous.close()
    def test_telegram_link_and_login(self):
        with self.db.transaction() as c:code=auth.issue_code(c,12345,"link")
        self.assertEqual(self.a.post("/api/auth/link",json={"code":code,"telegram_id":12345}).status_code,200)
        self.assertEqual(self.a.post("/api/auth/link",json={"code":code,"telegram_id":12345}).status_code,400)
        with self.db.transaction() as c:code=auth.issue_code(c,12345,"link")
        self.assertEqual(self.b.post("/api/auth/link",json={"code":code,"telegram_id":12345}).status_code,409)
        with self.db.transaction() as c:code=auth.issue_code(c,12345,"login")
        other=self.client()
        self.assertEqual(other.post("/api/auth/telegram",json={"code":code,"telegram_id":12345}).json()["id"],self.u["id"])
        self.assertEqual(other.post("/api/auth/telegram",json={"code":code,"telegram_id":12345}).status_code,400)
        other.close()
    def test_promo_and_referral(self):
        r=self.admin.post("/api/admin/promos",json={"code":"TEST10","percent":10,"max_uses":1})
        self.assertEqual(r.status_code,200)
        o=self.order(self.b,"test10")
        self.assertEqual(o["price"],404)
        self.assertEqual(self.a.post("/api/orders",json={"plan_id":"pro","name":"No","promo":"TEST10"}).status_code,400)
        self.b.post("/api/orders/"+o["id"]+"/simulate")
        self.assertEqual(self.a.get("/api/referrals").json()["simulated_orders"],1)
        self.assertEqual(self.a.get("/api/referrals").json()["registrations"],1)
    def test_support(self):
        tid=self.a.post("/api/tickets",json={"subject":"Help","body":"My server"}).json()["id"]
        self.assertEqual(self.b.get("/api/tickets/"+tid).status_code,404)
        self.assertEqual(self.admin.post("/api/tickets/"+tid+"/reply",json={"body":"Hello"}).status_code,200)
        self.assertEqual(len(self.a.get("/api/tickets/"+tid).json()["replies"]),2)
        self.a.post("/api/tickets/"+tid+"/close")
        self.assertEqual(self.admin.post("/api/tickets/"+tid+"/reply",json={"body":"again"}).status_code,409)
    def test_logout(self):
        self.a.post("/api/auth/logout")
        self.assertEqual(self.a.get("/api/auth/me").status_code,401)
        self.assertEqual(self.a.post("/api/auth/login",json={"email":"a@example.test","password":"incorrect-password"}).status_code,401)
    def test_expired_code(self):
        with self.db.transaction() as c:
            code=auth.issue_code(c,999,"login")
            c.execute("UPDATE telegram_codes SET expires=0")
        self.assertEqual(self.a.post("/api/auth/telegram",json={"code":code,"telegram_id":999}).status_code,400)

    def test_connect_and_rate_limit(self):
        with self.db.transaction() as c:code=auth.issue_code(c,56789,"connect")
        self.assertRegex(code,r"^[0-9]{6}$")
        self.assertEqual(self.a.post("/api/auth/link",json={"code":code,"telegram_id":56790}).status_code,400)
        for _ in range(4):
            wrong="000000" if code!="000000" else "000001"
            self.assertEqual(self.a.post("/api/auth/link",json={"code":wrong,"telegram_id":56789}).status_code,400)
        self.assertEqual(self.a.post("/api/auth/link",json={"code":code,"telegram_id":56789}).status_code,200)
        self.assertEqual(self.a.post("/api/auth/link",json={"code":code,"telegram_id":56789}).status_code,429)
    def test_connect_cancel_and_registration(self):
        with self.db.transaction() as c:
            code=auth.issue_code(c,777,"connect")
            auth.revoke_code(c,777)
        self.assertEqual(self.a.post("/api/auth/telegram",json={"code":code,"telegram_id":777}).status_code,400)
        with self.db.transaction() as c:code=auth.issue_code(c,888,"connect")
        other=self.client()
        self.assertEqual(other.post("/api/auth/telegram",json={"code":code,"telegram_id":888}).json()["telegram_id"],888)
        other.close()

    def test_checkout_promo_lifecycle(self):
        self.admin.post("/api/admin/promos",json={"code":"CHECK20","percent":20,"max_uses":1})
        a=self.order(self.a);b=self.order(self.b)
        route="/api/orders/"+a["id"]+"/promo"
        other="/api/orders/"+b["id"]+"/promo"
        self.assertEqual(self.b.put(route,json={"code":"CHECK20"}).status_code,404)
        self.assertEqual(self.a.put(route,json={"code":"  check20 "}).json()["price"],359)
        self.assertEqual(self.a.put(route,json={"code":"CHECK20"}).status_code,200)
        self.assertEqual(self.b.put(other,json={"code":"CHECK20"}).status_code,400)
        self.assertEqual(self.a.put(route,json={"code":"INVALID"}).status_code,400)
        self.assertEqual(self.a.get("/api/orders/"+a["id"]).json()["promo"],"CHECK20")
        self.assertEqual(self.a.put(route,json={"code":""}).json()["price"],449)
        self.assertEqual(self.b.put(other,json={"code":"CHECK20"}).json()["price"],359)
        self.assertEqual(self.b.post("/api/orders/"+b["id"]+"/simulate").status_code,200)
        self.assertEqual(self.b.put(other,json={"code":""}).status_code,409)
        self.assertEqual(self.a.put(route,json={"code":"CHECK20"}).status_code,400)

    def test_checkout_disabled_promo_and_cancel(self):
        self.admin.post("/api/admin/promos",json={"code":"CHECK10","percent":10,"max_uses":1})
        a=self.order(self.a);b=self.order(self.b)
        route="/api/orders/"+a["id"]+"/promo"
        other="/api/orders/"+b["id"]+"/promo"
        self.admin.post("/api/admin/promos/CHECK10",json={"active":False})
        self.assertEqual(self.a.put(route,json={"code":"CHECK10"}).status_code,400)
        self.admin.post("/api/admin/promos/CHECK10",json={"active":True})
        self.assertEqual(self.a.put(route,json={"code":"CHECK10"}).status_code,200)
        self.a.post("/api/orders/"+a["id"]+"/cancel")
        self.assertEqual(self.a.put(route,json={"code":""}).status_code,409)
        self.assertEqual(self.b.put(other,json={"code":"CHECK10"}).status_code,200)
