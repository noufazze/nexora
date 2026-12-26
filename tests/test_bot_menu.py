import tempfile,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import create_app
from app.db import Database
from app import auth
from bot_menu import Menu,CONNECT,HOME,CANCEL,PLANS,SERVERS,PROFILE,SUPPORT,PANEL,COMMAND,FILES,BACK

class BotMenus(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        path=Path(self.tmp.name)/"demo.db"
        self.db=Database(path)
        self.client=TestClient(create_app(path),base_url="http://127.0.0.1")
        self.client.post("/api/auth/register",json={"email":"tester@example.test","password":"safe-test-pass"})
        self.tg=34567
        async def api(tg,path,method,body):
            if path!="/catalog":
                with self.db.transaction() as c:
                    user=c.execute("SELECT id FROM users WHERE telegram_id=?",(tg,)).fetchone()
                    if not user:return None
                    token=auth.session(c,user["id"],60)
                r=self.client.request(method,"/api"+path,json=body,headers={"Cookie":"nexora_session="+token})
            else:r=self.client.get("/api"+path)
            self.assertLess(r.status_code,400,r.text)
            return r.json()
        async def issue(tg,purpose):
            with self.db.transaction() as c:return auth.issue_code(c,tg,purpose)
        async def revoke(tg):
            with self.db.transaction() as c:auth.revoke_code(c,tg)
        self.menu=Menu(api,issue,revoke)
    async def asyncTearDown(self):
        self.client.close()
        self.tmp.cleanup()
    async def click(self,text):return await self.menu.handle(self.tg,text)
    async def link(self):
        screen=await self.click(CONNECT)
        self.assertEqual(screen.rows,[[CANCEL]])
        code=self.menu.state(self.tg).code
        r=self.client.post("/api/auth/link",json={"code":code,"telegram_id":self.tg})
        self.assertEqual(r.status_code,200,r.text)
        self.assertNotIn([CONNECT],(await self.click(HOME)).rows)
    async def test_cancel_link_and_server_flow(self):
        self.assertIn([CONNECT],(await self.click("/start")).rows)
        await self.click(CONNECT)
        await self.click(CANCEL)
        with self.db.transaction() as c:self.assertIsNone(c.execute("SELECT * FROM telegram_codes").fetchone())
        await self.link()
        plans=await self.click(PLANS)
        first=plans.rows[0][0]
        self.assertIn("249",first)
        await self.click(first)
        await self.click("Создать заказ")
        versions=await self.click("Vanilla")
        checkout=await self.click(versions.rows[1][0])
        self.assertIn("#checkout=",checkout.text)
        self.assertNotIn("Подтвердить заказ",str(checkout.rows))
        oid=self.menu.state(self.tg).order
        self.assertEqual(self.client.get("/api/orders/"+oid).json()["status"],"pending")
        await self.click("Подтвердить заказ")
        self.assertEqual(self.client.get("/api/orders/"+oid).json()["status"],"pending")
        with self.db.transaction() as c:c.execute("INSERT INTO promos VALUES('FROMBOT',10,1,1)")
        r=self.client.put("/api/orders/"+oid+"/promo",json={"code":"FROMBOT"})
        self.assertEqual(r.json()["price"],224)
        self.assertIn("224",(await self.click("🔄 Проверить статус")).text)
        self.assertEqual(self.client.post("/api/orders/"+oid+"/simulate").status_code,200)
        created=await self.click("🔄 Проверить статус")
        self.assertIn("Vanilla",created.text)
        self.assertIn("Игроки:",created.text)
        self.assertIn("Панель",str(created.rows))
        listing=await self.click(SERVERS)
        self.assertEqual(listing.rows[0],["🎮 Vanilla"])
        await self.click(listing.rows[0][0])
        self.assertIn("Остановлен",(await self.click("⏹ Стоп")).text)
        self.assertIn("В сети",(await self.click("▶ Запуск")).text)
        self.assertEqual((await self.click(COMMAND)).rows,[[CANCEL]])
        await self.click("list")
        self.assertIn("server.properties",(await self.click(FILES)).text)
        await self.click(BACK)
        self.assertIn("#server=",(await self.click(PANEL)).text)
        self.assertIn("Vanilla",(await self.click(BACK)).text)
        self.assertEqual(self.client.get("/api/servers").json()[0]["name"],"Vanilla")
        self.assertIn("Серверы: 1",(await self.click(PROFILE)).text)
        self.assertIn("?ref=",(await self.click("🔗 Реферальная ссылка")).text)
    async def test_support_and_checkout_cancel(self):
        await self.link()
        await self.click(SUPPORT)
        await self.click("✉ Новое обращение")
        await self.click("Сервер")
        ticket=await self.click("Нужна помощь")
        self.assertIn("Нужна помощь",ticket.text)
        await self.click("✍ Ответить")
        self.assertIn("Дополнение",(await self.click("Дополнение")).text)
        self.assertIn("closed",(await self.click("✓ Закрыть")).text)
        p=await self.click(PLANS)
        await self.click(p.rows[0][0])
        await self.click("Создать заказ")
        v=await self.click("Cancel test")
        await self.click(v.rows[0][0])
        await self.click("Отменить заказ")
        self.assertEqual(self.client.get("/api/orders").json()[0]["status"],"cancelled")
