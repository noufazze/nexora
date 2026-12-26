"""Telegram transport for local Nexora. Bot never asks for Telegram login credentials."""
import asyncio,os
import httpx
from app import auth
from app.config import load_env
from app.miniapp import public_origin
load_env()
BASE="http://127.0.0.1:8000/api"
async def request(tg,path,method="GET",body=None):
    if path=="/catalog":
        async with httpx.AsyncClient(base_url=BASE,trust_env=False,timeout=10) as client:
            r=await client.get(path);r.raise_for_status();return r.json()
    db=auth.db_default()
    with db.transaction() as c:
        u=c.execute("SELECT id FROM users WHERE telegram_id=?",(tg,)).fetchone()
        if not u: return None
        token=auth.session(c,u["id"],ttl=60)
    try:
        async with httpx.AsyncClient(base_url=BASE,trust_env=False,cookies={"nexora_session":token},timeout=45) as client:
            r=await client.request(method,path,json=body)
            r.raise_for_status()
            return r.json()
    finally:
        with db.transaction() as c:c.execute("DELETE FROM sessions WHERE token=?",(auth.digest(token),))
def code(tg,purpose):
    with auth.db_default().transaction() as c:return auth.issue_code(c,tg,purpose)

async def main():
    from aiogram import Bot,Dispatcher,F
    from aiogram.types import Message,ReplyKeyboardMarkup,KeyboardButton,BotCommand,MenuButtonWebApp,WebAppInfo,InlineKeyboardMarkup,InlineKeyboardButton
    from bot_menu import Menu
    token=os.getenv("BOT_TOKEN")
    if not token:raise SystemExit("Заполни BOT_TOKEN в .env")
    bot=Bot(token);dp=Dispatcher()
    async def issue(tg,purpose):return await asyncio.to_thread(code,tg,purpose)
    async def revoke(tg):
        def work():
            with auth.db_default().transaction() as c:auth.revoke_code(c,tg)
        await asyncio.to_thread(work)
    origin=public_origin()
    mini_url=origin+"/mini" if origin else ""
    menu=Menu(request,issue,revoke,os.getenv("BOT_USERNAME",""),mini_url or "http://127.0.0.1:8000/")
    watchers={};locks={}
    async def send(tg,screen):
        kb=ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=t) for t in row] for row in screen.rows],resize_keyboard=True,is_persistent=False)
        await bot.send_message(tg,screen.text[:4000],reply_markup=kb)
        if mini_url and screen.app_path:
            await bot.send_message(tg,"Открыть панель Nexora",reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Открыть Mini App",web_app=WebAppInfo(url=mini_url+screen.app_path))]]))
    async def watch(tg,original,was_linked):
        try:
            for _ in range(60):
                await asyncio.sleep(5)
                async with locks[tg]:
                    if menu.state(tg) is not original:return
                    with auth.db_default().transaction() as c:
                        active=c.execute("SELECT 1 FROM telegram_codes WHERE telegram_id=? AND code=? AND expires>?",(tg,auth.code_digest(tg,original.code),int(__import__("time").time()))).fetchone()
                        linked=c.execute("SELECT 1 FROM users WHERE telegram_id=?",(tg,)).fetchone()
                    if not active:
                        await send(tg,await menu.home(tg,"✅ Аккаунт подключён." if linked and not was_linked else "Код использован или истёк."))
                        return
        except asyncio.CancelledError:
            raise
        except Exception:
            return
    @dp.message(F.text)
    async def message(m:Message):
        if not m.from_user or m.chat.type!="private":return
        tg=m.from_user.id
        lock=locks.setdefault(tg,asyncio.Lock())
        async with lock:
            try:
                old=menu.state(tg)
                linked=await request(tg,"/auth/me")
                screen=await menu.handle(tg,m.text)
                await send(tg,screen)
                state=menu.state(tg)
                if state.page=="connect" and state is not old:
                    if tg in watchers:watchers[tg].cancel()
                    watchers[tg]=asyncio.create_task(watch(tg,state,bool(linked)))
            except Exception as exc:
                try:
                    detail="Не удалось выполнить действие. Проверьте backend и состояние сервера."
                    if isinstance(exc,httpx.HTTPStatusError):
                        try:
                            value=exc.response.json().get("detail")
                            if isinstance(value,str):detail=value[:300]
                        except ValueError:pass
                    await send(tg,await menu.home(tg,detail))
                except Exception:
                    from bot_menu import Screen
                    await send(tg,Screen("Backend недоступен. Запустите run.py и нажмите /start.",[["/start"]]))
    try:
        await bot.set_my_commands([BotCommand(command="start",description="Главное меню")])
        if mini_url:
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="Nexora",web_app=WebAppInfo(url=mini_url)))
        await dp.start_polling(bot,handle_signals=True)
    finally:
        for task in watchers.values():task.cancel()
        await asyncio.gather(*watchers.values(),return_exceptions=True)
        await bot.session.close()
if __name__=="__main__":asyncio.run(main())
