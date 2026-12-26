"""Telegram Mini App authentication; enabled only for an explicitly configured HTTPS origin."""
import hashlib
import hmac
import json
import os
import time
from urllib.parse import parse_qsl, urlsplit

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field
from . import auth

MAX_AGE = 300
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}

def public_origin():
    value = os.getenv("NEXORA_MINIAPP_ORIGIN", "").strip().rstrip("/")
    if not value:
        return ""
    try:
        p = urlsplit(value)
        if p.scheme == "https" and p.hostname and p.hostname not in LOCAL_HOSTS and not p.username and not p.password and not p.path and not p.query and not p.fragment and p.netloc == p.netloc.lower():
            return value
    except ValueError:
        pass
    raise RuntimeError("NEXORA_MINIAPP_ORIGIN must be an HTTPS origin without a path")

def request_origin(request):
    scheme = {"ws":"http", "wss":"https"}.get(request.url.scheme, request.url.scheme)
    return scheme + "://" + request.headers.get("host", "")

def is_public(request):
    origin = public_origin()
    return bool(origin and request_origin(request) == origin and request.client and request.client.host in LOCAL_HOSTS)


def allowed_request(request):
    return is_public(request) or (
        request.url.hostname in LOCAL_HOSTS
        and (not request.client or request.client.host in LOCAL_HOSTS)
    )

def test_user_allowed(tg):
    expected = os.getenv("NEXORA_TEST_TG_ID", "").strip()
    return bool(expected and tg is not None and str(tg) == expected)

def verify_init_data(raw, token, now=None):
    failure = HTTPException(401, "Недействительные или просроченные данные Telegram. Откройте приложение заново.")
    if not token:
        raise HTTPException(503, "Telegram Mini App не настроено")
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True, max_num_fields=32)
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError()
        supplied = fields.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, supplied):
            raise ValueError()
        issued = int(fields["auth_date"])
        now = int(time.time()) if now is None else now
        if issued < now - MAX_AGE or issued > now + 30:
            raise ValueError()
        tg = json.loads(fields["user"])["id"]
        if type(tg) is not int or not 0 < tg <= 2**52:
            raise ValueError()
        return tg, expected, issued
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise failure from None

class InitData(BaseModel):
    init_data: str = Field(min_length=1, max_length=16384)

def install_miniapp(api, db):
    with db.transaction() as c:
        c.execute("CREATE TABLE IF NOT EXISTS miniapp_used(hash TEXT PRIMARY KEY, expires INTEGER NOT NULL)")

    @api.post("/api/auth/miniapp")
    def login(data: InitData, request: Request, response: Response):
        if not is_public(request) or request.headers.get("origin") != public_origin():
            raise HTTPException(403, "Mini App доступно только на настроенном HTTPS-адресе")
        tg, digest, issued = verify_init_data(data.init_data, os.getenv("BOT_TOKEN", ""))
        if not test_user_allowed(tg):
            raise HTTPException(403, "Private beta")
        with db.transaction() as c:
            user = c.execute("SELECT * FROM users WHERE telegram_id=?", (tg,)).fetchone()
            if not user:
                raise HTTPException(409, "Сначала войдите в существующий аккаунт Nexora и привяжите Telegram в профиле.")
            current = auth.find_user(c, request.cookies.get("nexora_session"))
            same_user = current and current["id"] == user["id"]
            c.execute("DELETE FROM miniapp_used WHERE expires<?", (int(time.time()),))
            used = c.execute("SELECT 1 FROM miniapp_used WHERE hash=?", (digest,)).fetchone()
            if used and not same_user:
                raise HTTPException(409, "Этот вход уже использован. Закройте и снова откройте Mini App.")
            if not used:
                c.execute("INSERT INTO miniapp_used VALUES(?,?)", (digest, issued+MAX_AGE+30))
            if same_user:
                return auth.safe_user(user)
            if current:
                c.execute("DELETE FROM sessions WHERE token=?", (auth.digest(request.cookies["nexora_session"]),))
            token = auth.session(c, user["id"])
            # CHIPS allows the session in Telegram Web's cross-site iframe.
            response.set_cookie("nexora_session", token, httponly=True, secure=True, samesite="none", max_age=86400, path="/")
            # Python 3.12 does not support the Partitioned cookie attribute natively.
            response.raw_headers[-1] = (b"set-cookie", response.raw_headers[-1][1] + b"; Partitioned")
            response.headers["Cache-Control"] = "no-store"
            return auth.safe_user(user)
