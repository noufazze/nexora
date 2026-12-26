"""Pterodactyl 1.x Client API adapter for explicitly selected servers.
The API key and short-lived Wings credentials stay in the backend.
No provisioning, billing or implicit discovery of customer servers.
"""
import os,re,json,time,threading
from collections import deque
from uuid import uuid5,NAMESPACE_URL
from urllib.parse import urlsplit
from datetime import datetime,timezone
from pathlib import PurePosixPath
import httpx
from fastapi import HTTPException
from websockets.sync.client import connect

def origin(url,websocket=False):
    p=urlsplit(url)
    schemes=("ws","wss") if websocket else ("http","https")
    if p.scheme not in schemes or not p.hostname or p.username or p.password or p.query or p.fragment:
        raise ValueError("Invalid Pterodactyl URL")
    if p.scheme in ("http","ws") and p.hostname not in {"localhost","127.0.0.1","::1"}:
        raise ValueError("HTTPS/WSS is required outside localhost")
    return (p.scheme,p.hostname,p.port or (443 if p.scheme in ("https","wss") else 80))

def file_path(value):
    if not value.startswith("/") or "\\" in value or "\x00" in value or len(value)>500 or any(x in {".",".."} for x in value.split("/")):
        raise HTTPException(422,"Недопустимый путь")
    return str(PurePosixPath(value))

def safe_attributes(r):
    return r.get("attributes",{})

def stamp():return datetime.now(timezone.utc).isoformat()

class PteroManager:
    def __init__(self,url,key,owner,identifiers,wings="",transport=None):
        self.url=url.rstrip("/")
        self.origin=origin(self.url)
        if urlsplit(self.url).path not in ("","/"):raise ValueError("Panel URL must be an origin")
        self.wings=origin(wings,True) if wings else None
        if wings and urlsplit(wings).path not in ("","/"):raise ValueError("Wings origin must not contain a path")
        if not owner.strip() or not key.strip():raise ValueError("Missing owner/key")
        ids=list(dict.fromkeys(x.strip().lower() for x in identifiers if x.strip()))
        if not 0<=len(ids)<=5 or any(not re.fullmatch(r"[0-9a-f]{8}",x) for x in ids):
            raise ValueError("Specify 1–5 Pterodactyl short server identifiers")
        self.owner=owner.strip().lower()
        self.client=httpx.Client(base_url=self.url,headers={"Authorization":"Bearer "+key,"Accept":"application/json"},timeout=httpx.Timeout(10.0,connect=4.0),follow_redirects=False,trust_env=False,transport=transport)
        self.servers={}
        for ident in ids:
            srv=PteroServer(self,ident);self.servers[srv.id]=srv
    @classmethod
    def from_env(cls):
        keys=["PTERO_URL","PTERO_CLIENT_KEY","PTERO_OWNER","PTERO_SERVERS"]
        vals=[os.getenv(k,"").strip() for k in keys]
        if not any(vals):return None
        if not all(vals[:3]):raise ValueError("Fill PTERO_URL, PTERO_CLIENT_KEY, PTERO_OWNER and PTERO_SERVERS or leave all blank")
        return cls(vals[0],vals[1],vals[2],vals[3].split(","),os.getenv("PTERO_WINGS_ORIGIN","").strip())
    def permits(self,u):return u["role"]=="admin" and (u.get("email") or "").lower()==self.owner
    def request(self,method,path,raw=False,**kw):
        try:
            # Bound upstream response size; never return upstream error bodies or credentials.
            with self.client.stream(method,path,**kw) as r:
                if r.status_code>=400:
                    messages={401:"Ключ инфраструктуры не принят",403:"Недостаточно прав инфраструктуры",404:"Объект инфраструктуры не найден",409:"Операция сейчас недоступна",422:"Nexora отклонил параметры",429:"Лимит запросов Nexora"}
                    raise HTTPException(r.status_code if r.status_code in {404,409,422,429} else 502,messages.get(r.status_code,"Ошибка инфраструктуры"))
                if not 200<=r.status_code<300:raise HTTPException(502,"Неожиданный ответ инфраструктуры")
                if r.status_code==204:return {}
                buf=bytearray()
                for chunk in r.iter_bytes():
                    buf.extend(chunk)
                    if len(buf)>2_000_000:raise HTTPException(502,"Ответ инфраструктуры слишком большой")
                return bytes(buf).decode("utf-8",errors="replace") if raw else json.loads(buf)
        except (httpx.HTTPError,ValueError,UnicodeError):raise HTTPException(502,"Нет ответа от инфраструктуры")
    def snapshots(self):return [x.snapshot() for x in self.servers.values()]
    def close(self):
        for s in self.servers.values():s.closed.set()
        for s in self.servers.values():
            if s.thread:s.thread.join(timeout=2)
        self.client.close()

class PteroServer:
    def __init__(self,manager,ident):
        self.manager=manager;self.ident=ident;self.id=uuid5(NAMESPACE_URL,manager.url+"/server/"+ident).hex
        self.base="/api/client/servers/"+ident
        self.meta={};self.meta_at=0;self.last=None;self.last_at=0
        self.lock=threading.RLock();self.loglock=threading.RLock()
        self.logs=deque(maxlen=300);self.thread=None;self.closed=threading.Event();self.last_console=0
    def get(self,suffix="",**kw):return self.manager.request("GET",self.base+suffix,**kw)
    def post(self,suffix,**kw):return self.manager.request("POST",self.base+suffix,**kw)
    def snapshot(self):
        with self.lock:
            now=time.monotonic()
            if self.last is not None and now-self.last_at<1.8:return dict(self.last)
            try:
                if not self.meta or now-self.meta_at>30 or self.meta.get("status")=="installing" or self.meta.get("is_installing"):
                    self.meta=safe_attributes(self.get());self.meta_at=now
                data={} if self.meta.get("is_installing") or self.meta.get("status") in {"installing","install_failed","reinstall_failed"} else safe_attributes(self.get("/resources"));m=data.get("resources",{})
                state="suspended" if data.get("is_suspended") or self.meta.get("is_suspended") else "installing" if self.meta.get("is_installing") or self.meta.get("status")=="installing" else data.get("current_state","unknown")
                state={"running":"online"}.get(state,state)
                if self.meta.get("status") in {"install_failed","reinstall_failed"}:state="install_failed"
                if state not in {"online","offline","starting","stopping","suspended","installing","install_failed"}:state="unknown"
                error=None
            except HTTPException as e:
                m={};state="install_failed" if self.meta.get("status") in {"install_failed","reinstall_failed"} else "installing" if self.meta.get("is_installing") or self.meta.get("status")=="installing" else "unavailable";error=None if state=="installing" else str(e.detail)
            a=self.meta;limits=a.get("limits",{})
            allocs=a.get("relationships",{}).get("allocations",{}).get("data",[])
            default=next((safe_attributes(x) for x in allocs if safe_attributes(x).get("is_default")), {})
            host=default.get("ip_alias") or default.get("ip")
            address=(str(host)+":"+str(default.get("port"))) if host and default.get("port") else "—"
            gb=lambda x:round(x/1024**3,2) if isinstance(x,(int,float)) else None
            gib=lambda x:round(x/1024,2) if isinstance(x,(int,float)) and x>0 else None
            self.last={"id":self.id,"order_id":None,"name":a.get("name","Nexora "+self.ident),"version":"Nexora","provider":"pterodactyl","panel_url":self.manager.url+"/server/"+self.ident,
                "address":address,"state":state,"error":error,"expires_at":None,"simulation":False,
                "plan":{"name":"NEXORA","ram":gib(limits.get("memory")),"cpu":limits.get("cpu"),"disk":gib(limits.get("disk"))},
                "metrics":{"cpu":m.get("cpu_absolute"),"ram_gb":gb(m.get("memory_bytes")),"disk_gb":gb(m.get("disk_bytes")),"players":None,"max_players":None,"network_rx":m.get("network_rx_bytes"),"network_tx":m.get("network_tx_bytes")}}
            self.last_at=time.monotonic();return dict(self.last)
    def power(self,action):
        if action not in {"start","stop","restart"}:raise HTTPException(400,"Недопустимое действие")
        self.post("/power",json={"signal":action})
        with self.lock:self.last_at=0
        return self.snapshot()
    def command(self,command):
        if not command.strip() or any(x in command for x in "\r\n\x00"):raise HTTPException(422,"Введите одну команду")
        self.post("/command",json={"command":command})
        return {"message":"Команда передана серверу"}
    def note(self,msg):
        with self.loglock:self.logs.append({"message":str(msg)[:3000],"created_at":stamp()})
    def console(self):
        with self.loglock:
            self.last_console=time.monotonic()
            if not self.manager.wings:
                return [{"message":"Настройте PTERO_WINGS_ORIGIN для консоли либо откройте оригинальную панель.","created_at":stamp()}]
            if not self.thread or not self.thread.is_alive():
                self.thread=threading.Thread(target=self._stream,daemon=True);self.thread.start()
            return list(self.logs)
    def _stream(self):
        while not self.closed.is_set() and time.monotonic()-self.last_console<25:
            try:
                credentials=self.get("/websocket")["data"];socket=credentials["socket"]
                if origin(socket,True)!=self.manager.wings:
                    raise ValueError("Wings origin mismatch")
                with connect(socket,origin=self.manager.url,open_timeout=4,close_timeout=1,max_size=1_000_000,proxy=None) as ws:
                    ws.send(json.dumps({"event":"auth","args":[credentials["token"]]}))
                    authenticated=False;deadline=time.monotonic()+8
                    while not self.closed.is_set() and time.monotonic()-self.last_console<25:
                        if not authenticated and time.monotonic()>deadline:raise ValueError("authentication timeout")
                        try:msg=json.loads(ws.recv(timeout=2))
                        except TimeoutError:continue
                        ev=msg.get("event");args=msg.get("args") or []
                        if ev=="auth success" and not authenticated:
                            authenticated=True
                            with self.loglock:self.logs.clear()
                            self.note("[NEXORA] Консоль Wings подключена")
                            ws.send(json.dumps({"event":"send logs","args":[None]}))
                        elif ev=="console output" and authenticated and args:self.note(args[0])
                        elif ev in {"token expiring","token expired","jwt error"}:break
            except Exception:
                self.note("[NEXORA] Консоль Wings недоступна; проверьте адрес, TLS и права ключа.")
            if self.closed.wait(3):break
    def files(self,directory="/"):
        data=self.get("/files/list",params={"directory":file_path(directory)}).get("data",[])
        rows=[]
        for x in data[:500]:
            a=safe_attributes(x);name=a.get("name","")
            if not name or "/" in name or "\\" in name or name in {".",".."}:continue
            rows.append({"name":name,"size":a.get("size",0),"is_file":bool(a.get("is_file")),"is_symlink":bool(a.get("is_symlink")),"editable":bool(a.get("is_editable")),"modified_at":a.get("modified_at")})
        return rows
    def read(self,path):
        path=file_path(path)
        if path=="/":raise HTTPException(422,"Выберите файл")
        content=self.get("/files/contents",params={"file":path},raw=True)
        if len(content)>100_000:raise HTTPException(413,"Файл слишком большой для редактора Nexora")
        return {"path":path,"content":content}
    def write(self,path,content):
        self.post("/files/write",params={"file":file_path(path)},content=content.encode("utf-8"),headers={"Content-Type":"text/plain"})
        return {"saved":True}
    def backups(self):
        return [{k:a.get(k) for k in ("uuid","name","is_successful","is_locked","bytes","created_at","completed_at")} for a in map(safe_attributes,self.get("/backups").get("data",[]))]
    def create_backup(self,name):
        a=safe_attributes(self.post("/backups",json={"name":name}))
        return {"uuid":a.get("uuid"),"name":a.get("name")}
    def schedules(self):
        return [{k:a.get(k) for k in ("id","name","is_active","next_run_at","last_run_at","cron")} for a in map(safe_attributes,self.get("/schedules").get("data",[]))]
