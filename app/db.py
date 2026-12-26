import sqlite3
from contextlib import contextmanager
from pathlib import Path
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,telegram_id INTEGER UNIQUE,role TEXT NOT NULL DEFAULT 'user',refcode TEXT UNIQUE NOT NULL,referred_by TEXT REFERENCES users(id),created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS telegram_codes(code TEXT PRIMARY KEY,telegram_id INTEGER NOT NULL,purpose TEXT NOT NULL,expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS telegram_attempts(telegram_id INTEGER NOT NULL, attempted_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_telegram_attempts ON telegram_attempts(telegram_id,attempted_at);
CREATE TABLE IF NOT EXISTS promos(code TEXT PRIMARY KEY,percent INTEGER NOT NULL,active INTEGER NOT NULL DEFAULT 1,max_uses INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),plan_id TEXT NOT NULL,name TEXT NOT NULL,version TEXT NOT NULL,price INTEGER NOT NULL,base_price INTEGER NOT NULL,promo TEXT REFERENCES promos(code),status TEXT NOT NULL DEFAULT 'pending',created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS servers(id TEXT PRIMARY KEY,order_id TEXT UNIQUE NOT NULL REFERENCES orders(id),name TEXT NOT NULL,version TEXT NOT NULL,plan_id TEXT NOT NULL,external_id TEXT NOT NULL,address TEXT NOT NULL,state TEXT NOT NULL,expires_at TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS eula_consents(server_id TEXT PRIMARY KEY REFERENCES servers(id),user_id TEXT NOT NULL REFERENCES users(id),accepted_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,server_id TEXT NOT NULL REFERENCES servers(id),message TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files(server_id TEXT NOT NULL REFERENCES servers(id),name TEXT NOT NULL,content TEXT NOT NULL,PRIMARY KEY(server_id,name));
CREATE TABLE IF NOT EXISTS renewals(id TEXT PRIMARY KEY,server_id TEXT NOT NULL REFERENCES servers(id),created_at TEXT NOT NULL,price INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tickets(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),subject TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'open',created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS replies(id INTEGER PRIMARY KEY AUTOINCREMENT,ticket_id TEXT NOT NULL REFERENCES tickets(id),author_id TEXT NOT NULL REFERENCES users(id),body TEXT NOT NULL,created_at TEXT NOT NULL);
"""
class Database:
    def __init__(self,path):
        self.path=str(path)
        Path(self.path).parent.mkdir(parents=True,exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        finally:
            conn.close()
        with self.transaction() as c:
            cols=c.execute("PRAGMA table_info(orders)").fetchall()
            if cols and "user_id" not in {r["name"] for r in cols}: raise RuntimeError("Use a new v0.2 database; v0.1 has no account ownership.")
            c.executescript(SCHEMA)
    @contextmanager
    def transaction(self, write=True):
        conn=sqlite3.connect(self.path,timeout=30)
        conn.row_factory=sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA synchronous=NORMAL")
        try:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally: conn.close()
