import time,threading,re
from fastapi import Depends,HTTPException,Request,Response
from pydantic import BaseModel,Field
from . import auth
from .miniapp import is_public
class Credentials(BaseModel):
    email:str=Field(max_length=254)
    password:str=Field(min_length=10,max_length=128)
    ref:str=Field(default="",max_length=32)
class Code(BaseModel):
    code:str=Field(pattern=r"^[0-9]{6}$")
    telegram_id:int=Field(gt=0,le=2**52)
    ref:str=Field(default="",max_length=32)
class Ticket(BaseModel):
    subject:str=Field(min_length=1,max_length=120)
    body:str=Field(min_length=1,max_length=3000)
class Reply(BaseModel):
    body:str=Field(min_length=1,max_length=3000)
class Promo(BaseModel):
    code:str=Field(min_length=3,max_length=30)
    percent:int=Field(ge=1,le=90)
    max_uses:int=Field(ge=1,le=10000)
class Toggle(BaseModel):
    active:bool

def install(api,db,current,admin):
    attempts=[];lock=threading.Lock()
    def limit():
        with lock:
            t=time.monotonic()
            attempts[:]=[x for x in attempts if t-x<60]
            if len(attempts)>=30: raise HTTPException(429,"Слишком много попыток. Подождите минуту.")
            attempts.append(t)
    def cookie(c,response,uid,request):
        token=auth.session(c,uid)
        response.set_cookie("nexora_session",token,httponly=True,secure=is_public(request),samesite="strict",max_age=86400,path="/")
        return auth.safe_user(c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone())
    @api.post("/api/auth/register")
    def register(request:Request,data:Credentials,response:Response):
        limit()
        with db.transaction() as c:
            uid=auth.create_user(c,email=data.email,password=data.password,ref=data.ref)
            return cookie(c,response,uid,request)
    @api.post("/api/auth/login")
    def login(request:Request,data:Credentials,response:Response):
        limit()
        with db.transaction() as c:
            u=c.execute("SELECT * FROM users WHERE email=?",(data.email.strip().lower(),)).fetchone()
            if not u or not auth.password_ok(data.password,u["password"]): raise HTTPException(401,"Неверный email или пароль")
            return cookie(c,response,u["id"],request)
    @api.post("/api/auth/telegram")
    def telegram(request:Request,data:Code,response:Response):
        limit()
        auth.code_attempt(db,data.telegram_id)
        with db.transaction() as c:
            uid=auth.redeem(c,data.code,"login",ref=data.ref,telegram_id=data.telegram_id)
            return cookie(c,response,uid,request)
    @api.post("/api/auth/link")
    def link(data:Code,u=Depends(current)):
        limit()
        auth.code_attempt(db,data.telegram_id)
        with db.transaction() as c:
            uid=auth.redeem(c,data.code,"link",current=u,telegram_id=data.telegram_id)
            return auth.safe_user(c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone())
    @api.get("/api/auth/me")
    def me(u=Depends(current)):return auth.safe_user(u)
    @api.post("/api/auth/logout")
    def logout(request:Request,response:Response):
        with db.transaction() as c:
            token=request.cookies.get("nexora_session")
            if token:c.execute("DELETE FROM sessions WHERE token=?",(auth.digest(token),))
        response.delete_cookie("nexora_session")
        return {"ok":True}
    @api.get("/api/referrals")
    def referrals(u=Depends(current)):
        with db.transaction(write=False) as c:
            count=c.execute("SELECT COUNT(*) FROM users WHERE referred_by=?",(u["id"],)).fetchone()[0]
            purchases=c.execute("SELECT COUNT(*) FROM orders o JOIN users u ON u.id=o.user_id WHERE u.referred_by=? AND o.status='simulated'",(u["id"],)).fetchone()[0]
            return {"code":u["refcode"],"registrations":count,"simulated_orders":purchases}
    @api.get("/api/tickets")
    def tickets(u=Depends(current)):
        with db.transaction(write=False) as c:
            if u["role"]=="admin":rows=c.execute("SELECT * FROM tickets ORDER BY created_at DESC")
            else:rows=c.execute("SELECT * FROM tickets WHERE user_id=? ORDER BY created_at DESC",(u["id"],))
            return [dict(r) for r in rows]
    def ticket(c,tid,u):
        r=c.execute("SELECT * FROM tickets WHERE id=?",(tid,)).fetchone()
        if not r or (r["user_id"]!=u["id"] and u["role"]!="admin"):raise HTTPException(404,"Обращение не найдено")
        return dict(r)
    @api.post("/api/tickets")
    def new_ticket(data:Ticket,u=Depends(current)):
        if not data.subject.strip() or not data.body.strip():raise HTTPException(422,"Заполните поля")
        with db.transaction() as c:
            tid=auth.uid()
            c.execute("INSERT INTO tickets VALUES(?,?,?,'open',?)",(tid,u["id"],data.subject.strip(),auth.now()))
            c.execute("INSERT INTO replies(ticket_id,author_id,body,created_at) VALUES(?,?,?,?)",(tid,u["id"],data.body,auth.now()))
            return {"id":tid}
    @api.get("/api/tickets/{tid}")
    def get_ticket(tid:str,u=Depends(current)):
        with db.transaction(write=False) as c:
            t=ticket(c,tid,u)
            t["replies"]=[dict(r) for r in c.execute("SELECT r.body,r.created_at,u.role FROM replies r JOIN users u ON u.id=r.author_id WHERE r.ticket_id=? ORDER BY r.id",(tid,))]
            return t
    @api.post("/api/tickets/{tid}/reply")
    def reply(tid:str,data:Reply,u=Depends(current)):
        with db.transaction() as c:
            t=ticket(c,tid,u)
            if t["status"]!="open":raise HTTPException(409,"Обращение закрыто")
            if not data.body.strip():raise HTTPException(422,"Пустой ответ")
            c.execute("INSERT INTO replies(ticket_id,author_id,body,created_at) VALUES(?,?,?,?)",(tid,u["id"],data.body,auth.now()))
            return {"ok":True}
    @api.post("/api/tickets/{tid}/close")
    def close(tid:str,u=Depends(current)):
        with db.transaction() as c:
            ticket(c,tid,u)
            c.execute("UPDATE tickets SET status='closed' WHERE id=?",(tid,))
            return {"ok":True}
    @api.get("/api/admin")
    def overview(u=Depends(admin)):
        with db.transaction(write=False) as c:
            return {"users":[auth.safe_user(r) for r in c.execute("SELECT * FROM users ORDER BY created_at DESC LIMIT 200")],"orders":[dict(r) for r in c.execute("SELECT * FROM orders ORDER BY created_at DESC LIMIT 200")],"promos":[dict(r) for r in c.execute("SELECT p.*,(SELECT COUNT(*) FROM orders o WHERE o.promo=p.code AND o.status IN ('pending','simulated')) uses FROM promos p")],"total":c.execute("SELECT COALESCE(SUM(price),0) FROM orders WHERE status='simulated'").fetchone()[0]+c.execute("SELECT COALESCE(SUM(price),0) FROM renewals").fetchone()[0],"tickets":c.execute("SELECT COUNT(*) FROM tickets WHERE status='open'").fetchone()[0]}
    @api.post("/api/admin/promos")
    def promo(data:Promo,u=Depends(admin)):
        code=data.code.strip().upper()
        if not re.fullmatch(r"[A-Z0-9_-]{3,30}",code):raise HTTPException(422,"Допустимы латинские буквы, цифры, _ и -")
        with db.transaction() as c:
            if c.execute("SELECT code FROM promos WHERE code=?",(code,)).fetchone():raise HTTPException(409,"Промокод существует")
            c.execute("INSERT INTO promos VALUES(?,?,1,?)",(code,data.percent,data.max_uses))
            return {"code":code}
    @api.post("/api/admin/promos/{code}")
    def toggle(code:str,data:Toggle,u=Depends(admin)):
        with db.transaction() as c:
            if not c.execute("UPDATE promos SET active=? WHERE code=?",(int(data.active),code)).rowcount:raise HTTPException(404,"Промокод не найден")
            return {"ok":True}
