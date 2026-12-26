"""One administrator-only, loopback Paper process. Never provisions customer orders."""
import json, os, socket, struct, subprocess, threading, time
from collections import deque
from pathlib import Path
from datetime import datetime, timezone
from fastapi import HTTPException
import psutil

LOCAL_ID="00000000000000000000000000000001"
HOST="127.0.0.1"
PORT=25565

def varint(n):
    out=bytearray()
    while n>127:
        out.append((n&127)|128);n>>=7
    out.append(n);return bytes(out)

def read_exact(s,n):
    data=bytearray()
    while len(data)<n:
        chunk=s.recv(n-len(data))
        if not chunk:raise ValueError("closed socket")
        data.extend(chunk)
    return bytes(data)

def read_varint(s):
    v=0
    for i in range(5):
        b=read_exact(s,1)[0];v|=(b&127)<<(7*i)
        if not b&128:return v
    raise ValueError("invalid varint")

def status_ping():
    """Read Minecraft status; no credentials and no remote endpoints."""
    try:
        with socket.create_connection((HOST,PORT),timeout=.35) as s:
            host=HOST.encode()
            packet=b"\x00"+varint(769)+varint(len(host))+host+struct.pack(">H",PORT)+b"\x01"
            s.sendall(varint(len(packet))+packet+b"\x01\x00")
            length=read_varint(s)
            if not 2<=length<=1024*1024 or read_varint(s)!=0:return None
            size=read_varint(s)
            if not 0<size<=length:return None
            r=json.loads(read_exact(s,size))
            return {"players":int(r["players"]["online"]),"max_players":int(r["players"]["max"])}
    except (OSError,ValueError,KeyError,TypeError):return None

def port_busy():
    try:
        with socket.create_connection((HOST,PORT),timeout=.2):return True
    except OSError:return False

class LocalPaper:
    def __init__(self,folder,java,owner):
        self.folder=Path(folder).expanduser().resolve();self.java=Path(java).expanduser().resolve()
        self.owner=owner.strip().lower()
        self.lock=threading.RLock();self.proc=None;self.monitor=None;self.logs=deque(maxlen=300)
        self.transition=None;self.closed=False;self.ready=False
    @classmethod
    def from_env(cls):
        values=[os.getenv(k,"") for k in ("NEXORA_MC_DIR","NEXORA_JAVA","NEXORA_MC_OWNER")]
        return cls(*values) if all(values) else None
    def permits(self,u):
        return u["role"]=="admin" and (u.get("email") or "").lower()==self.owner
    def validate(self):
        if not self.java.is_file() or not (self.folder/"paper.jar").is_file():
            raise HTTPException(409,"Проверьте NEXORA_MC_DIR, NEXORA_JAVA и paper.jar")
        try:
            eula=(self.folder/"eula.txt").read_text(encoding="utf-8-sig")
            props=(self.folder/"server.properties").read_text(encoding="utf-8-sig")
        except OSError:raise HTTPException(409,"Не найдены eula.txt или server.properties")
        kv=dict(line.split("=",1) for line in props.splitlines() if "=" in line and not line.startswith("#"))
        if not any(x.strip()=="eula=true" for x in eula.splitlines()):
            raise HTTPException(409,"Сначала самостоятельно примите Minecraft EULA")
        for k,v in {"server-ip":HOST,"server-port":str(PORT),"online-mode":"true","enable-rcon":"false"}.items():
            if kv.get(k)!=v:raise HTTPException(409,f"Для локального теста требуется {k}={v}")
    def note(self,msg):
        self.logs.append({"message":str(msg)[:2000],"created_at":datetime.now(timezone.utc).isoformat()})
    def running(self):
        return self.proc is not None and self.proc.poll() is None
    def _reader(self,p):
        try:
            for line in p.stdout:
                with self.lock:
                    if self.proc is p:
                        self.note(line.rstrip())
                        if "Done (" in line:self.ready=True
        finally:
            with self.lock:
                if self.proc is p:
                    self.ready=False;self.note("[NEXORA] Java завершена")
                if p.stdin and not p.stdin.closed:p.stdin.close()
            p.stdout.close()
    def _start(self):
        if self.closed:raise HTTPException(409,"Backend завершает работу")
        if self.running():return
        if port_busy():raise HTTPException(409,"Порт уже занят. Остановите старый сервер командой stop в его консоли.")
        self.validate();self.logs.clear();self.ready=False
        env={k:v for k,v in os.environ.items() if k not in {"BOT_TOKEN","BOT_USERNAME"} and not k.startswith(("NEXORA_","PTERO_"))}
        try:
            self.proc=subprocess.Popen([str(self.java),"-Xms1G","-Xmx2G","-jar","paper.jar","--nogui"],cwd=self.folder,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",bufsize=1,env=env,shell=False,creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name=="nt" else 0,start_new_session=os.name!="nt")
        except OSError as e:raise HTTPException(409,"Не удалось запустить Java") from e
        try:self.monitor=psutil.Process(self.proc.pid);self.monitor.cpu_percent()
        except psutil.Error:self.monitor=None
        self.note("[NEXORA] Запуск Paper")
        threading.Thread(target=self._reader,args=(self.proc,),daemon=True).start()
    def _send(self,cmd):
        if not self.running():raise HTTPException(409,"Сервер не запущен через Nexora")
        try:
            self.proc.stdin.write(cmd+"\n");self.proc.stdin.flush()
        except (OSError,ValueError):raise HTTPException(409,"Консоль недоступна")
    def _finish(self,p,restart):
        try:p.wait(timeout=45)
        except subprocess.TimeoutExpired:
            with self.lock:self.note("[NEXORA] Сервер не остановился за 45 секунд. Проверьте консоль.")
        else:
            with self.lock:
                if restart and not self.closed:
                    try:self._start()
                    except HTTPException as e:self.note("[NEXORA] "+str(e.detail))
        finally:
            with self.lock:self.transition=None
    def power(self,action):
        with self.lock:
            if self.transition:raise HTTPException(409,"Дождитесь завершения текущего действия")
            if action=="start" or (action=="restart" and not self.running()):
                self._start()
            elif self.running():
                self._send("stop");self.transition="restarting" if action=="restart" else "stopping"
                threading.Thread(target=self._finish,args=(self.proc,action=="restart"),daemon=True).start()
            elif port_busy():raise HTTPException(409,"Этот процесс запущен вручную. Остановите его в исходной консоли.")
        return self.snapshot()
    def command(self,cmd):
        cmd=cmd.strip()
        if not cmd.lstrip("/").strip() or any(c in cmd for c in "\r\n\x00"):
            raise HTTPException(422,"Введите одну команду Minecraft")
        if cmd.lstrip("/").split()[0].lower().split(":")[-1] in {"stop","restart"}:
            raise HTTPException(400,"Для остановки и перезапуска используйте кнопки")
        with self.lock:
            if self.transition or not self.ready:raise HTTPException(409,"Дождитесь запуска сервера")
            self._send(cmd);self.note("> "+cmd)
        return {"message":"Команда отправлена. Ответ появится в консоли."}
    def snapshot(self):
        with self.lock:
            active=self.running();state=self.transition or ("online" if active and self.ready else "starting" if active else "external" if port_busy() else "offline")
            values=status_ping() if state=="online" else None
            cpu=ram=None
            if active and self.monitor:
                try:
                    cpu=round(self.monitor.cpu_percent()/max(1,psutil.cpu_count() or 1),1)
                    ram=round(self.monitor.memory_info().rss/1024**3,2)
                except psutil.Error:pass
            return {"id":LOCAL_ID,"order_id":None,"name":"Local Paper","version":"Paper 1.21.4","address":f"{HOST}:{PORT}","state":state,"expires_at":None,"simulation":False,"plan":{"name":"LOCAL","ram":2,"cpu":None,"disk":None},"metrics":{"cpu":cpu,"ram_gb":ram,"disk_gb":None,"players":values["players"] if values else None,"max_players":values["max_players"] if values else None}}
    def console(self):
        with self.lock:return list(self.logs)
    def files(self):
        # Only a fixed configuration file; secrets are redacted, edits remain manual.
        try:
            with (self.folder/"server.properties").open(encoding="utf-8-sig",errors="replace") as f:raw=f.read(20000)
        except OSError:return []
        lines=[line.split("=")[0]+"=[скрыто]" if any(k in line.lower().split("=",1)[0] for k in ("password","secret","token","key")) else line for line in raw.splitlines()]
        return [{"name":"server.properties","content":"\n".join(lines),"readonly":True}]
    def close(self):
        with self.lock:
            self.closed=True;p=self.proc
            if not self.running():return
            try:self._send("stop")
            except HTTPException:return
        try:p.wait(timeout=45)
        except subprocess.TimeoutExpired:print("Paper не завершился; проверьте процесс Java вручную.")
