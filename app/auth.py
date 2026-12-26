import hashlib,hmac,secrets,time,re,os
from pathlib import Path
from datetime import datetime,timezone
from uuid import uuid4
from fastapi import HTTPException
from .db import Database
ROOT=Path(__file__).resolve().parents[1]
def db_default(): return Database(os.getenv("NEXORA_DB",str(ROOT/"data"/"nexora-v02.db")))
def now(): return datetime.now(timezone.utc).isoformat()
def uid(): return uuid4().hex
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def password_hash(p,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+":"+hashlib.scrypt(p.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()
def password_ok(p,stored):
    return bool(stored and hmac.compare_digest(password_hash(p,stored.split(":")[0]),stored))
def create_user(c,email=None,password=None,telegram_id=None,ref=None,role="user"):
    if email:
        email=email.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",email) or len(email)>254: raise HTTPException(422,"Некорректный email")
        if c.execute("SELECT id FROM users WHERE email=?",(email,)).fetchone(): raise HTTPException(409,"Аккаунт уже существует")
    referred=c.execute("SELECT id FROM users WHERE refcode=?",(ref or "",)).fetchone()
    user=uid()
    c.execute("INSERT INTO users VALUES(?,?,?,?,?,?,?,?)",(user,email,password_hash(password) if password else None,telegram_id,role,secrets.token_hex(6),referred["id"] if referred else None,now()))
    return user
def session(c,user,ttl=86400):
    token=secrets.token_urlsafe(32)
    c.execute("INSERT INTO sessions VALUES(?,?,?)",(digest(token),user,int(time.time())+ttl))
    return token
def find_user(c,token):
    if not token:return None
    return c.execute("SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=? AND s.expires>?",(digest(token),int(time.time()))).fetchone()
def safe_user(u):
    return {k:u[k] for k in ("id","email","telegram_id","role","refcode","created_at")}
def code_digest(tg,code):
    return digest(f"{tg}:{code}")
def issue_code(c,tg,purpose="connect"):
    if purpose not in ("login","link","connect"): raise ValueError("invalid purpose")
    c.execute("DELETE FROM telegram_codes WHERE telegram_id=? OR expires<=?",(tg,int(time.time())))
    code=f"{secrets.randbelow(1000000):06d}"
    c.execute("INSERT INTO telegram_codes VALUES(?,?,?,?)",(code_digest(tg,code),tg,purpose,int(time.time())+300))
    return code
def revoke_code(c,tg):
    c.execute("DELETE FROM telegram_codes WHERE telegram_id=?",(tg,))
def code_attempt(db,tg):
    # Count attempts in a separate committed transaction, even when redeem fails.
    t=int(time.time())
    with db.transaction() as c:
        c.execute("DELETE FROM telegram_attempts WHERE attempted_at<=?",(t-300,))
        per=c.execute("SELECT COUNT(*) FROM telegram_attempts WHERE telegram_id=?",(tg,)).fetchone()[0]
        total=c.execute("SELECT COUNT(*) FROM telegram_attempts WHERE attempted_at>?",(t-60,)).fetchone()[0]
        if per>=5 or total>=30: raise HTTPException(429,"Слишком много попыток. Подождите несколько минут.")
        c.execute("INSERT INTO telegram_attempts VALUES(?,?)",(tg,t))
def redeem(c,code,purpose,current=None,ref=None,telegram_id=None):
    r=c.execute("SELECT * FROM telegram_codes WHERE code=? AND telegram_id=? AND purpose IN (?, 'connect') AND expires>?",(code_digest(telegram_id,code.strip()),telegram_id,purpose,int(time.time()))).fetchone()
    if not r: raise HTTPException(400,"Код недействителен или истёк")
    u=c.execute("SELECT * FROM users WHERE telegram_id=?",(r["telegram_id"],)).fetchone()
    if purpose=="link":
        if not current: raise HTTPException(401,"Войдите в аккаунт сайта")
        if u and u["id"]!=current["id"]: raise HTTPException(409,"Telegram уже привязан к другому аккаунту")
        if current["telegram_id"] and current["telegram_id"]!=r["telegram_id"]: raise HTTPException(409,"Аккаунт уже связан")
        c.execute("UPDATE users SET telegram_id=? WHERE id=?",(r["telegram_id"],current["id"]))
        user=current["id"]
    else:
        user=u["id"] if u else create_user(c,telegram_id=r["telegram_id"],ref=ref)
    c.execute("DELETE FROM telegram_codes WHERE code=?",(r["code"],))
    return user
