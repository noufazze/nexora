from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4
import os
from fastapi import FastAPI, HTTPException, Request, Depends, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .db import Database
from .provider import MockProvider
from .local_provider import LocalPaper,LOCAL_ID
from .ptero_provider import PteroManager
from . import auth
from .miniapp import allowed_request, is_public, request_origin, public_origin, install_miniapp, test_user_allowed
import time, threading
from .catalog import versions as live_versions

ROOT = Path(__file__).resolve().parents[1]
PLANS = [
    {"id":"start","name":"START","ram":2,"cpu":1,"disk":15,"price":249},
    {"id":"pro","name":"PRO","ram":4,"cpu":2,"disk":30,"price":449},
    {"id":"ultra","name":"ULTRA","ram":8,"cpu":4,"disk":60,"price":799},
]
VERSIONS = ["Paper 1.21.4","Vanilla 1.21.4","Paper 1.20.4","Paper 1.16.5"]
def now(): return datetime.now(timezone.utc)
def stamp(): return now().isoformat()
def uid(): return uuid4().hex
def plan_for(pid):
    for p in PLANS:
        if p["id"] == pid: return p
    raise HTTPException(404,"Тариф не найден")
def get_server(c,sid,user_id):
    s = c.execute("SELECT s.* FROM servers s JOIN orders o ON o.id=s.order_id WHERE s.id=? AND o.user_id=?", (sid,user_id)).fetchone()
    if not s: raise HTTPException(404,"Сервер не найден")
    if datetime.fromisoformat(s["expires_at"]) <= now() and s["state"] not in {"expired","deleted"}:
        c.execute("UPDATE servers SET state='expired' WHERE id=?", (sid,))
        s = c.execute("SELECT s.* FROM servers s JOIN orders o ON o.id=s.order_id WHERE s.id=? AND o.user_id=?", (sid,user_id)).fetchone()
    return dict(s)
def event(c,sid,msg):
    c.execute("INSERT INTO events(server_id,message,created_at) VALUES(?,?,?)",(sid,msg,stamp()))
def enrich(s):
    return {**s,"plan":plan_for(s["plan_id"]), "metrics":{"cpu":12 if s["state"]=="online" else 0,"ram_gb":round(plan_for(s["plan_id"])["ram"]*.6,1) if s["state"]=="online" else 0,"disk_gb":1.2,"players":0,"max_players":20}, "simulation":True}
class OrderIn(BaseModel):
    plan_id: str
    name: str = Field(min_length=1,max_length=40)
    version: str = "Paper 1.21.4"
    promo: str = Field(default="",max_length=40)
class PromoIn(BaseModel):
    code: str = Field(default="",max_length=40)
class PowerIn(BaseModel):
    action: Literal["start","stop","restart"]
class CommandIn(BaseModel):
    command: str = Field(min_length=1,max_length=300)
class FileIn(BaseModel):
    content: str = Field(max_length=20000)
class RenewalIn(BaseModel):
    request_id: str = Field(min_length=8,max_length=100)

def create_app(db_path=None,local_provider=None,ptero_provider=None):
    db = Database(db_path or os.getenv("NEXORA_DB", str(ROOT/"data"/"nexora-v02.db")))
    provider = MockProvider()
    local = local_provider if local_provider is not None else LocalPaper.from_env()
    ptero=ptero_provider if ptero_provider is not None else PteroManager.from_env()
    from .provision import Provisioner
    key=os.getenv("PTERO_APPLICATION_KEY", "").strip()
    provision=Provisioner(ptero,key) if ptero and key else None
    from functools import wraps
    lifecycle_lock=threading.RLock()
    def serialized(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            with lifecycle_lock:
                return fn(*args, **kwargs)
        return wrapped
    managed={}
    from .ports import forward
    port_errors={}
    with db.transaction() as c:
        for r in c.execute("SELECT id,external_id FROM servers WHERE external_id LIKE 'ptero:%'"):
            if provision: managed[r["id"]]=provision.adapter(r["external_id"][6:])
    def managed_snapshot(sid, row):
        if sid not in managed: raise HTTPException(503,"Настройте Application API")
        result=managed[sid].snapshot()
        result.update(managed=True,id=sid,order_id=row["order_id"],expires_at=row["expires_at"],version=row["version"],panel_url=None)
        host=os.getenv("PTERO_PUBLIC_HOST", "")
        if host and ":" in result["address"]:result["address"]=host+":"+result["address"].rsplit(":",1)[1]
        if result["state"]=="offline":
            try:
                if not kernel_ready(managed[sid],row["version"]):
                    result.update(state="install_failed",error="Ядро отсутствует или пустое")
            except HTTPException:
                pass
        if row["state"]=="expired":result["state"]="expired"
        if row["state"]=="deleted":result["state"]="deleted"
        if port_errors.get(sid):result["error"]=port_errors[sid]
        return result
    def view_row(row):
        return managed_snapshot(row["id"],row) if row["external_id"].startswith("ptero:") else enrich(row)
    missing_servers=set()
    @serialized
    def sync_servers():
        with db.transaction(write=False) as c:
            rows=c.execute("SELECT id,order_id,external_id FROM servers WHERE external_id LIKE 'ptero:%' AND state!='deleted'").fetchall()
        if not rows:
            missing_servers.clear()
            return
        try:
            remote_ids={a['identifier'] for a in provision.pages('servers')}
            absent={r['id'] for r in rows if r['external_id'][6:] not in remote_ids}
            confirmed=[]
            for r in rows:
                if r['id'] not in absent or r['id'] not in missing_servers:continue
                remote=provision.req('GET','servers/external/nexora-'+r['order_id'],missing=True)
                if remote is None:confirmed.append(r)
        except Exception:
            missing_servers.clear()
            raise
        if confirmed:
            with db.transaction() as c:
                for r in confirmed:
                    changed=c.execute("UPDATE servers SET state='deleted' WHERE id=? AND external_id=? AND state!='deleted'",(r['id'],r['external_id'])).rowcount
                    if changed:event(c,r['id'],'Nexora: удаление подтверждено Application API')
            for r in confirmed:
                srv=managed.get(r['id'])
                if srv:srv.closed.set()
                port_errors.pop(r['id'],None)
        missing_servers.clear()
        missing_servers.update(absent-{r['id'] for r in confirmed})
    @serialized
    def suspend_expired():
        with db.transaction(write=False) as c:
            rows=c.execute("SELECT * FROM servers WHERE external_id LIKE 'ptero:%' AND state!='deleted'").fetchall()
        for row in rows:
            if datetime.fromisoformat(row['expires_at'])>now():continue
            remote=provision.req('GET','servers/external/nexora-'+row['order_id'],missing=True)
            if remote and remote['attributes']['identifier']==row['external_id'][6:]:
                a=remote['attributes']
                if not a.get('suspended') and a.get('status')!='suspended':provision.req('POST',f"servers/{a['id']}/suspend")
                with db.transaction() as c:
                    c.execute("UPDATE servers SET state='expired' WHERE id=?",(row['id'],))
    from contextlib import asynccontextmanager
    import asyncio
    @asynccontextmanager
    async def lifespan(_):
        async def expiry_loop():
            while True:
                for job in (sync_servers,suspend_expired,extra_tick):
                    try:await asyncio.to_thread(job)
                    except Exception:
                        import logging
                        logging.getLogger("nexora").exception("Background job failed: %s",job.__name__)
                await asyncio.sleep(30)
        task=asyncio.create_task(expiry_loop()) if provision else None
        try:yield
        finally:
            if task:
                task.cancel()
                try:await task
                except asyncio.CancelledError:pass
            if local:await asyncio.to_thread(local.close)
            for srv in managed.values():srv.closed.set()
            for srv in managed.values():
                if srv.thread:await asyncio.to_thread(srv.thread.join,2)
            if provision:provision.http.close()
            if ptero:await asyncio.to_thread(ptero.close)
    api = FastAPI(title="Nexora Hosting",version="0.1.0",lifespan=lifespan)
    def local_access(u):
        if not local or not local.permits(u):raise HTTPException(404,"Сервер не найден")
        return local
    def ptero_access(sid,u):
        if sid in managed:
            with db.transaction() as c:
                row=get_server(c,sid,u["id"])
                if row["state"] in {"expired","deleted"}:raise HTTPException(409,"Срок аренды истёк")
            return managed[sid]
        if not ptero or not ptero.permits(u) or sid not in ptero.servers:raise HTTPException(404,"Сервер не найден")
        return ptero.servers[sid]
    def is_ptero(sid):return ptero is not None and (sid in ptero.servers or sid in managed)
    @api.middleware("http")
    async def local_only(request: Request, call_next):
        from fastapi.responses import JSONResponse
        if not allowed_request(request):
            return JSONResponse({"detail":"Local access only"},status_code=403)
        if is_public(request):
            path = request.url.path.rstrip("/") or "/"
            method = request.method
            if (path.startswith("/api/admin")
                or (path.startswith("/api/auth/") and path not in {"/api/auth/miniapp", "/api/auth/me", "/api/auth/logout"})
                or path.endswith("/renew")
                or path in {"/docs", "/redoc", "/openapi.json"}):
                return JSONResponse({"detail":"Private beta"}, status_code=403)
        origin = request.headers.get("origin")
        if request.method not in ("GET","HEAD","OPTIONS"):
            if (is_public(request) or origin) and origin != request_origin(request):
                return JSONResponse({"detail":"Cross-origin request blocked"},status_code=403)
        return await call_next(request)
    def current(request:Request):
        with db.transaction(write=False) as c:
            u=auth.find_user(c,request.cookies.get("nexora_session"))
            if not u: raise HTTPException(401,"Войдите в аккаунт")
            if is_public(request) and not test_user_allowed(u["telegram_id"]):
                raise HTTPException(403,"Private beta")
            return dict(u)
    def admin(u=Depends(current)):
        if u["role"]!="admin": raise HTTPException(403,"Только администратор")
        return u
    from .account_routes import install
    install(api,db,current,admin)
    install_miniapp(api,db)
    @api.websocket("/api/live/{sid}")
    async def live_socket(ws:WebSocket,sid:str):
        import asyncio
        if not allowed_request(ws) or ws.headers.get("origin") != request_origin(ws):
            await ws.close(code=1008);return
        await ws.accept()
        previous=None
        try:
            while True:
                u=await asyncio.to_thread(current,ws)
                payload={"server":await asyncio.to_thread(server,sid,u)}
                if ws.query_params.get("console")=="1":payload["logs"]=await asyncio.to_thread(console,sid,u)
                if payload!=previous:
                    await ws.send_json(payload);previous=payload
                try:
                    msg=await asyncio.wait_for(ws.receive(),timeout=2)
                    if msg["type"]=="websocket.disconnect":break
                except asyncio.TimeoutError:pass
        except (WebSocketDisconnect,HTTPException,RuntimeError):
            try:await ws.close(code=1008)
            except RuntimeError:pass

    @api.get("/api/config")
    def config(): return {"bot_username":os.getenv("BOT_USERNAME","").lstrip("@"),"miniapp_enabled":bool(public_origin())}
    @api.get("/api/catalog")
    def catalog(): return {"plans":PLANS,"versions":live_versions() if provision else VERSIONS,"simulation":True}
    @api.get("/api/capacity")
    def capacity(u=Depends(current)):
        if not provision:return {"simulation":True,"plans":{p["id"]:True for p in PLANS}}
        resources=provision.capacity()
        return {**resources,"plans":{p["id"]:p["ram"]*1024<=resources["free_ram"] and p["disk"]*1024<=resources["free_disk"] and resources["free_ports"]>0 for p in PLANS}}
    @api.get("/api/orders")
    def orders(u=Depends(current)):
        with db.transaction(write=False) as c:
            return [dict(r) for r in c.execute("SELECT * FROM orders WHERE user_id=? ORDER BY created_at DESC",(u["id"],))]
    def discount(c,raw,base,exclude=""):
        code=raw.strip().upper() or None
        if not code:return None,base
        promo=c.execute("SELECT * FROM promos WHERE code=? AND active=1",(code,)).fetchone()
        uses=c.execute("SELECT COUNT(*) FROM orders WHERE promo=? AND status IN ('pending','simulated') AND id<>?",(code,exclude)).fetchone()[0]
        if not promo:raise HTTPException(400,"Промокод не найден или отключён")
        if uses>=promo["max_uses"]:raise HTTPException(400,"Лимит применений промокода исчерпан")
        return code,max(1,base*(100-promo["percent"])//100)
    @api.post("/api/orders",status_code=201)
    @serialized
    def order(data:OrderIn,u=Depends(current)):
        p=plan_for(data.plan_id)
        name=data.name.strip()
        if not name or data.version not in (live_versions() if provision else VERSIONS): raise HTTPException(422,"Проверь название и версию")
        if provision:provision.check_capacity(p)
        oid=uid()
        with db.transaction() as c:
            code,price=discount(c,data.promo,p["price"])
            c.execute("INSERT INTO orders(id,user_id,plan_id,name,version,price,base_price,promo,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(oid,u["id"],p["id"],name,data.version,price,p["price"],code,stamp()))
            return dict(c.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone())
    @api.get("/api/orders/{oid}")
    def get_order(oid:str,u=Depends(current)):
        with db.transaction(write=False) as c:
            o=c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(oid,u["id"])).fetchone()
            if not o: raise HTTPException(404,"Заказ не найден")
            return dict(o)
    @api.put("/api/orders/{oid}/promo")
    @serialized
    def order_promo(oid:str,data:PromoIn,u=Depends(current)):
        # Validate and reserve a use atomically; a failed replacement leaves the old discount intact.
        with db.transaction() as c:
            o=c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(oid,u["id"])).fetchone()
            if not o:raise HTTPException(404,"Заказ не найден")
            if o["status"]!="pending":raise HTTPException(409,"Промокод можно изменить только до оплаты")
            code,price=discount(c,data.code,o["base_price"],oid)
            c.execute("UPDATE orders SET promo=?,price=? WHERE id=?",(code,price,oid))
            return dict(c.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone())
    @api.post("/api/orders/{oid}/simulate")
    @serialized
    def simulate(oid:str,u=Depends(current)):
        with db.transaction() as c:
            o=c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(oid,u["id"])).fetchone()
            if not o: raise HTTPException(404,"Заказ не найден")
            s=c.execute("SELECT id FROM servers WHERE order_id=?",(oid,)).fetchone()
            existing=get_server(c,s["id"],u["id"]) if s else None
        if existing: return view_row(existing)
        if o["status"]!="pending": raise HTTPException(409,"Заказ закрыт")
        sid=uid()
        if provision:
            remote=provision.create(dict(o),plan_for(o["plan_id"]))
            managed[sid]=provision.adapter(remote["identifier"])
            external={"external_id":"ptero:"+remote["identifier"],"address":"—"}
            try:
                alloc=next((a for a in provision.pages(f"nodes/{provision.node}/allocations") if a["id"]==remote.get("allocation")),None)
                if alloc:port_errors[sid]=forward(alloc["port"])
            except HTTPException:port_errors[sid]="Не удалось проверить игровой порт"
        else: external=provider.provision(sid)
        with db.transaction() as c:
            c.execute("INSERT INTO servers VALUES(?,?,?,?,?,?,?,?,?,?)",(sid,oid,o["name"],o["version"],o["plan_id"],external["external_id"],external["address"],"online",(now()+timedelta(days=30)).isoformat(),stamp()))
            c.execute("UPDATE orders SET status='simulated' WHERE id=?",(oid,))
            c.execute("INSERT INTO files VALUES(?,?,?)",(sid,"server.properties","motd=Nexora\nmax-players=20\nonline-mode=true\n"))
            event(c,sid,"Nexora: сервер создан" if provision else "[VIRTUAL] Виртуальный сервер создан. Реального игрового процесса нет.")
            row=get_server(c,sid,u["id"])
        return view_row(row)
    @api.post("/api/orders/{oid}/cancel")
    @serialized
    def cancel(oid:str,u=Depends(current)):
        with db.transaction() as c:
            o=c.execute("SELECT status FROM orders WHERE id=? AND user_id=?",(oid,u["id"])).fetchone()
            if not o: raise HTTPException(404,"Заказ не найден")
            if o["status"]=="simulated": raise HTTPException(409,"Сервер уже создан")
            c.execute("UPDATE orders SET status='cancelled' WHERE id=?",(oid,))
            return {"status":"cancelled"}
    @api.get("/api/servers")
    def servers(u=Depends(current)):
        with db.transaction() as c:
            rows=[get_server(c,r["id"],u["id"]) for r in c.execute("SELECT s.id FROM servers s JOIN orders o ON o.id=s.order_id WHERE o.user_id=? AND s.state!='deleted' ORDER BY s.created_at DESC",(u["id"],)).fetchall()]
        rows=[view_row(r) for r in rows]
        if provision:rows=[r for r in rows if not r.get("simulation")]
        if not provision and local and local.permits(u):rows.insert(0,local.snapshot())
        if ptero and ptero.permits(u):rows=ptero.snapshots()+rows
        return rows
    @api.get("/api/servers/{sid}")
    def server(sid:str,u=Depends(current)):
        if sid in managed:
            with db.transaction() as c: row=get_server(c,sid,u["id"])
            return view_row(row)
        if is_ptero(sid):return ptero_access(sid,u).snapshot()
        if sid==LOCAL_ID:return local_access(u).snapshot()
        with db.transaction() as c: row=get_server(c,sid,u["id"])
        return view_row(row)
    @api.post("/api/servers/{sid}/power")
    @serialized
    def power(sid:str, data:PowerIn,u=Depends(current)):
        if sid in managed:
            srv=ptero_access(sid,u)
            if data.action in {"start","restart"}:
                state=srv.snapshot()["state"]
                if state not in {"offline","online"}:
                    return {"installation_pending":True}
                require_kernel(sid,srv,u)
                if not has_consent(sid,u):
                    return {"eula_required":True}
                ensure_eula(srv)
            srv.power(data.action)
            with db.transaction() as c: row=get_server(c,sid,u["id"])
            return view_row(row)
        if is_ptero(sid):return ptero_access(sid,u).power(data.action)
        if sid==LOCAL_ID:return local_access(u).power(data.action)
        with db.transaction() as c:
            s=get_server(c,sid,u["id"])
            if s["state"]=="expired": raise HTTPException(409,"Срок аренды истёк")
            state=provider.power(s["state"],data.action)
            c.execute("UPDATE servers SET state=? WHERE id=?",(state,sid))
            event(c,sid,"[VIRTUAL] Power: "+data.action)
            return view_row(get_server(c,sid,u["id"]))
    @api.get("/api/servers/{sid}/console")
    def console(sid:str,u=Depends(current)):
        if is_ptero(sid):return ptero_access(sid,u).console()
        if sid==LOCAL_ID:return local_access(u).console()
        with db.transaction() as c:
            get_server(c,sid,u["id"])
            return [dict(r) for r in c.execute("SELECT * FROM (SELECT * FROM events WHERE server_id=? ORDER BY id DESC LIMIT 100) ORDER BY id",(sid,))]
    @api.post("/api/servers/{sid}/console")
    def command(sid:str,data:CommandIn,u=Depends(current)):
        if is_ptero(sid):return ptero_access(sid,u).command(data.command)
        if sid==LOCAL_ID:return local_access(u).command(data.command)
        with db.transaction() as c:
            s=get_server(c,sid,u["id"])
            if s["state"]!="online": raise HTTPException(409,"Сервер выключен")
            event(c,sid,"> "+data.command)
            result=provider.command(data.command)
            event(c,sid,result)
            return {"message":result}
    @api.get("/api/servers/{sid}/files")
    def files(sid:str,u=Depends(current)):
        if is_ptero(sid):return ptero_access(sid,u).files()
        if sid==LOCAL_ID:return local_access(u).files()
        with db.transaction() as c:
            get_server(c,sid,u["id"])
            return [dict(r) for r in c.execute("SELECT name,content FROM files WHERE server_id=?",(sid,))]
    @api.put("/api/servers/{sid}/files/{name}")
    def edit_file(sid:str,name:str,data:FileIn,u=Depends(current)):
        if is_ptero(sid):ptero_access(sid,u);raise HTTPException(400,"Используйте файловый менеджер Nexora")
        if sid==LOCAL_ID:local_access(u);raise HTTPException(403,"Реальные файлы пока доступны только для чтения")
        with db.transaction() as c:
            get_server(c,sid,u["id"])
            result=c.execute("UPDATE files SET content=? WHERE server_id=? AND name=?",(data.content,sid,name))
            if not result.rowcount: raise HTTPException(404,"Файл не найден")
            return {"saved":True}
    @api.post("/api/servers/{sid}/renew")
    @serialized
    def renew(sid:str,data:RenewalIn,u=Depends(current)):
        if is_ptero(sid) and sid not in managed:ptero_access(sid,u);raise HTTPException(400,"Подключённый сервер не является заказом")
        if sid==LOCAL_ID:local_access(u);raise HTTPException(400,"Локальный сервер не требует аренды")
        with db.transaction() as c:
            s=get_server(c,sid,u["id"])
            if s["state"]=="deleted":raise HTTPException(409,"Сервер удалён")
            existing=c.execute("SELECT server_id FROM renewals WHERE id=?",(data.request_id,)).fetchone()
        if existing:
            if existing["server_id"]!=sid: raise HTTPException(409,"Повторный идентификатор")
            return view_row(s)
        if sid in managed and s['state']=='expired':
            a=provision.req('GET','servers/external/nexora-'+s['order_id'])['attributes']
            if a['identifier']!=managed[sid].ident:raise HTTPException(409,'Несовпадение сервера')
            if a.get('suspended') or a.get('status')=='suspended':provision.req('POST',f"servers/{a['id']}/unsuspend")
        with db.transaction() as c:
            expiry=max(datetime.fromisoformat(s["expires_at"]),now())+timedelta(days=30)
            c.execute("INSERT INTO renewals VALUES(?,?,?,?)",(data.request_id,sid,stamp(),plan_for(s["plan_id"])["price"]))
            c.execute("UPDATE servers SET expires_at=?,state=? WHERE id=?",(expiry.isoformat(),"offline" if s["state"]=="expired" else s["state"],sid))
            event(c,sid,"[VIRTUAL] Продление на 30 дней")
            row=get_server(c,sid,u["id"])
        return view_row(row)
    class PteroWrite(BaseModel):
        path:str=Field(max_length=500)
        content:str=Field(max_length=100000)
    class BackupIn(BaseModel):
        name:str=Field(min_length=1,max_length=80)
    @api.delete("/api/servers/{sid}")
    @serialized
    def delete_managed(sid:str,u=Depends(current)):
        if not provision or sid not in managed:raise HTTPException(404,"Сервер не найден")
        with db.transaction() as c:
            row=get_server(c,sid,u["id"])
        remote=provision.req("GET","servers/external/nexora-"+row["order_id"],missing=True)
        if remote:
            a=remote["attributes"]
            if a["identifier"]!=managed[sid].ident:raise HTTPException(409,"Несовпадение сервера")
            provision.req("DELETE","servers/"+str(a["id"]))
        with db.transaction() as c:
            c.execute("UPDATE servers SET state='deleted' WHERE id=?",(sid,))
            managed[sid].closed.set()
            return {"deleted":True}
    def kernel_ready(srv,version):
        from .catalog import profiles
        profile=profiles().get(version.split(" ",1)[0],{})
        jar=profile.get("environment",{}).get("SERVER_JARFILE","server.jar")
        files={f["name"]:f for f in srv.files("/")}
        def present(name):
            f=files.get(name,{})
            return f.get("is_file") and not f.get("is_symlink") and f.get("size",0)>0
        if version.startswith("NeoForge "):return bool(present("unix_args.txt"))
        if version.startswith("Forge "):return bool(present("unix_args.txt") or present(jar))
        return bool(present(jar))
    def require_kernel(sid,srv,u):
        with db.transaction(write=False) as c:
            row=get_server(c,sid,u["id"])
        if not kernel_ready(srv,row["version"]):
            raise HTTPException(409,"Ядро отсутствует или пустое. Повторите установку.")
    @api.post("/api/servers/{sid}/reinstall")
    @serialized
    def reinstall(sid:str,u=Depends(current)):
        if not provision or sid not in managed:raise HTTPException(404,"Сервер не найден")
        srv=ptero_access(sid,u)
        state=srv.snapshot()["state"]
        if state not in {"offline","install_failed"}:raise HTTPException(409,"Остановите сервер и дождитесь завершения операций")
        with db.transaction(write=False) as c:row=get_server(c,sid,u["id"])
        if state=="offline" and kernel_ready(srv,row["version"]):raise HTTPException(409,"Ядро уже установлено")
        a=provision.req("GET","servers/external/nexora-"+row["order_id"])["attributes"]
        if a["identifier"]!=srv.ident:raise HTTPException(409,"Несовпадение сервера")
        provision.req("POST",f"servers/{a['id']}/reinstall")
        with srv.lock:srv.meta_at=0;srv.last_at=0
        return {"requested":True}
    def has_consent(sid,u):
        with db.transaction(write=False) as c:
            return c.execute("SELECT 1 FROM eula_consents WHERE server_id=? AND user_id=?",(sid,u["id"])).fetchone() is not None
    def file_eula(srv):
        files = srv.files("/")
        exists = any(
            f["name"] == "eula.txt" and f["is_file"]
            for f in files
        )
        if not exists:
            return False
        try:
            content = srv.read("/eula.txt")["content"]
            return any(
                line.strip().lower() == "eula=true"
                for line in content.splitlines()
            )
        except HTTPException as e:
            if e.status_code == 404:
                return False
            raise

    def ensure_eula(srv):
        if not file_eula(srv):
            srv.write("/eula.txt","# Accepted by the Nexora account owner\neula=true\n")
    @api.get("/api/servers/{sid}/installation")
    def installation(sid:str,u=Depends(current)):
        srv=ptero_access(sid,u)
        state=srv.snapshot()["state"]
        if sid in managed and state=="offline":
            with db.transaction(write=False) as c:row=get_server(c,sid,u["id"])
            if not kernel_ready(srv,row["version"]):state="install_failed"
        accepted=has_consent(sid,u) if sid in managed else None
        if sid not in managed and state in {"offline","online"}:
            try:accepted=file_eula(srv)
            except HTTPException as e:
                if e.status_code not in {409,429,502,503,504}:raise
        return {"state":state,"eula_accepted":accepted}
    @api.post("/api/servers/{sid}/eula")
    @serialized
    def accept_eula(sid:str,u=Depends(current)):
        srv=ptero_access(sid,u)
        state=srv.snapshot()["state"]
        if state not in {"offline","online"}:raise HTTPException(409,"Дождитесь окончания установки")
        if sid in managed:
            require_kernel(sid,srv,u)
            with db.transaction() as c:
                c.execute("INSERT OR IGNORE INTO eula_consents VALUES(?,?,?)",(sid,u["id"],stamp()))
        ensure_eula(srv)
        if state=="offline":srv.power("start")
        return {"saved":True}
    @api.get("/api/servers/{sid}/sftp")
    def sftp(sid:str,u=Depends(current)):
        srv=ptero_access(sid,u)
        a=srv.get().get("attributes",{})
        d=a.get("sftp_details",{})
        return {"host":os.getenv("PTERO_PUBLIC_HOST") or d.get("ip"),"port":d.get("port"),"available":False,"note":"Для безопасного SFTP необходим отдельный аккаунт инфраструктуры для каждого клиента. Общие учётные данные не выдаются."}
    @api.put("/api/servers/{sid}/upload")
    async def upload(sid:str,path:str,request:Request,u=Depends(current)):
        srv=ptero_access(sid,u)
        from .ptero_provider import file_path
        path=file_path(path)
        if path=="/":raise HTTPException(422,"Укажите файл")
        data=bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data)>20*1024*1024:raise HTTPException(413,"Лимит 20 МиБ")
        import asyncio
        await asyncio.to_thread(srv.post,"/files/write",params={"file":path},content=bytes(data),headers={"Content-Type":"application/octet-stream"})
        return {"saved":True}
    @api.get("/api/servers/{sid}/ptero/files")
    def ptero_files(sid:str,directory:str="/",u=Depends(current)):return ptero_access(sid,u).files(directory)
    @api.get("/api/servers/{sid}/ptero/file")
    def ptero_file(sid:str,path:str,u=Depends(current)):return ptero_access(sid,u).read(path)
    @api.put("/api/servers/{sid}/ptero/file")
    def ptero_write(sid:str,data:PteroWrite,u=Depends(current)):return ptero_access(sid,u).write(data.path,data.content)
    class FileAction(BaseModel):
        directory: str = "/"
        name: str = Field(min_length=1,max_length=255)
        action: str
        new_name: str = ""
    @api.post("/api/servers/{sid}/ptero/file-action")
    @serialized
    def file_action(sid:str,data:FileAction,u=Depends(current)):
        from .ptero_provider import file_path
        srv=ptero_access(sid,u)
        root=file_path(data.directory)
        def leaf(name):
            if not name.strip() or name in {".",".."} or len(name)>255 or any(c in name for c in ("/","\\","\x00")):
                raise HTTPException(422,"Недопустимое имя")
            return name
        name=leaf(data.name)
        rows={f["name"]:f for f in srv.files(root)}
        if data.action in {"create-file","create-folder"}:
            if name in rows:raise HTTPException(409,"Имя уже существует")
            if data.action=="create-file":return srv.write(root.rstrip("/")+"/"+name,"")
            return srv.post("/files/create-folder",json={"root":root,"name":name})
        if name not in rows:raise HTTPException(404,"Файл не найден")
        if rows[name]["is_symlink"]:raise HTTPException(422,"Символические ссылки не поддерживаются")
        if data.action=="delete":return srv.post("/files/delete",json={"root":root,"files":[name]})
        if data.action=="rename":
            new=leaf(data.new_name)
            if new in rows:raise HTTPException(409,"Имя уже существует")
            return srv.manager.request("PUT",srv.base+"/files/rename",json={"root":root,"files":[{"from":name,"to":new}]})
        if data.action=="unzip":
            if not rows[name]["is_file"] or not name.lower().endswith((".zip",".tar",".tar.gz",".tgz",".tar.bz2",".tar.xz")):
                raise HTTPException(422,"Выберите поддерживаемый архив")
            if srv.snapshot()["state"]!="offline":raise HTTPException(409,"Остановите сервер перед распаковкой")
            return srv.post("/files/decompress",json={"root":root,"file":name})
        raise HTTPException(422,"Неизвестное действие")
    @api.get("/api/servers/{sid}/ptero/backups")
    def ptero_backups(sid:str,u=Depends(current)):return ptero_access(sid,u).backups()
    @api.post("/api/servers/{sid}/ptero/backups")
    def ptero_backup(sid:str,data:BackupIn,u=Depends(current)):return ptero_access(sid,u).create_backup(data.name)
    @api.post("/api/servers/{sid}/backups/{bid}/restore")
    def restore_backup(sid:str,bid:str,u=Depends(current)):
        srv=ptero_access(sid,u)
        from uuid import UUID
        try: bid=str(UUID(bid))
        except ValueError: raise HTTPException(422,"Некорректная копия")
        if srv.snapshot()["state"]!="offline":raise HTTPException(409,"Остановите сервер перед восстановлением")
        return srv.post("/backups/"+bid+"/restore",json={"truncate":False})
    @api.delete("/api/servers/{sid}/backups/{bid}")
    def delete_backup(sid:str,bid:str,u=Depends(current)):
        srv=ptero_access(sid,u)
        from uuid import UUID
        try: bid=str(UUID(bid))
        except ValueError: raise HTTPException(422,"Некорректная копия")
        return srv.manager.request("DELETE",srv.base+"/backups/"+bid)
    @api.get("/api/servers/{sid}/ptero/schedules")
    def ptero_schedules(sid:str,u=Depends(current)):return ptero_access(sid,u).schedules()
    @api.get("/api/stats")
    def stats(u=Depends(current)):
        with db.transaction() as c:
            devices=[get_server(c,r["id"],u["id"]) for r in c.execute("SELECT s.id FROM servers s JOIN orders o ON o.id=s.order_id WHERE o.user_id=? AND s.state!='deleted'",(u["id"],)).fetchall()]
            amount=c.execute("SELECT COALESCE(SUM(price),0) FROM orders WHERE status='simulated' AND user_id=?",(u["id"],)).fetchone()[0]
            renewals=c.execute("SELECT COALESCE(SUM(r.price),0) FROM renewals r JOIN servers s ON s.id=r.server_id JOIN orders o ON o.id=s.order_id WHERE o.user_id=?",(u["id"],)).fetchone()[0]
            result={"servers":len(devices),"online":0,"orders":c.execute("SELECT COUNT(*) FROM orders WHERE user_id=?",(u["id"],)).fetchone()[0],"simulated_total":amount+renewals}
        result["online"]=sum(view_row(s)["state"]=="online" for s in devices)
        if not provision and local and local.permits(u):
            result["servers"]+=1
            result["online"]+=int(local.snapshot()["state"]=="online")
        if ptero and ptero.permits(u):
            remote=ptero.snapshots();result["servers"]+=len(remote);result["online"]+=sum(s["state"]=="online" for s in remote)
        return result
    from .extras import setup
    extra_tick=setup(api,db,current,ptero_access,managed)
    api.mount("/assets",StaticFiles(directory=ROOT/"web"),name="assets")
    @api.get("/")
    def index(): return FileResponse(ROOT/"web"/"index.html")
    @api.get("/mini")
    def mini(): return FileResponse(ROOT/"web"/"mini.html")
    return api

# Factory mode avoids a persistent database during import in tests.
