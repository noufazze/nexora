"""Optional live-server features, using the existing authenticated adapter."""
import time, re, hashlib, json
from urllib.parse import urlsplit
from fastapi import HTTPException, Depends
from pydantic import BaseModel, Field
import httpx

class BackupPolicy(BaseModel):
    enabled: bool
    hours: int = Field(default=24, ge=6, le=168)
class Install(BaseModel):
    version_id: str = Field(pattern=r'^[A-Za-z0-9]{1,32}$')

def setup(api, db, current, access, managed):
    with db.transaction() as c:
        c.execute('CREATE TABLE IF NOT EXISTS backup_policy(server_id TEXT PRIMARY KEY REFERENCES servers(id), hours INTEGER NOT NULL, next_at INTEGER NOT NULL)')
    @api.get('/api/servers/{sid}/backup-policy')
    def policy(sid:str,u=Depends(current)):
        access(sid,u)
        with db.transaction(write=False) as c:
            r=c.execute('SELECT hours,next_at FROM backup_policy WHERE server_id=?',(sid,)).fetchone()
            return {'enabled':bool(r),'hours':r['hours'] if r else 24}
    @api.put('/api/servers/{sid}/backup-policy')
    def save_policy(sid:str,data:BackupPolicy,u=Depends(current)):
        access(sid,u)
        if sid not in managed:raise HTTPException(409,'Только для арендованных серверов')
        with db.transaction() as c:
            c.execute('DELETE FROM backup_policy WHERE server_id=?',(sid,))
            if data.enabled:c.execute('INSERT INTO backup_policy VALUES(?,?,?)',(sid,data.hours,int(time.time())+data.hours*3600))
        return {'saved':True}
    @api.get('/api/servers/{sid}/addons')
    def search(sid:str,q:str='',u=Depends(current)):
        access(sid,u)
        try:
            version,loaders,folder=selection(sid)
            if not loaders:return []
            facets=json.dumps([['versions:'+version],['categories:'+x for x in loaders],['project_type:'+('plugin' if folder=='/plugins' else 'mod')]])
            r=httpx.get('https://api.modrinth.com/v2/search',params={'query':q[:100],'limit':20,'facets':facets},headers={'User-Agent':'NexoraHost/0.1.0'},timeout=10);r.raise_for_status()
            return [{k:x.get(k) for k in ('project_id','title','description','project_type','versions')} for x in r.json()['hits']]
        except (httpx.HTTPError,ValueError,KeyError):raise HTTPException(502,'Каталог дополнений недоступен')
    @api.get('/api/servers/{sid}/addons/{project}/versions')
    def addon_versions(sid:str,project:str,u=Depends(current)):
        access(sid,u)
        if not re.fullmatch('[A-Za-z0-9]{1,32}',project):raise HTTPException(422,'Некорректный проект')
        try:
            r=httpx.get('https://api.modrinth.com/v2/project/'+project+'/version',timeout=10);r.raise_for_status()
            version,loaders,_=selection(sid)
            return [{k:x.get(k) for k in ('id','name','game_versions','loaders')} for x in r.json() if version in x.get('game_versions',[]) and set(loaders).intersection(x.get('loaders',[]))][:100]
        except (httpx.HTTPError,ValueError):raise HTTPException(502,'Каталог дополнений недоступен')
    def selection(sid):
        with db.transaction(write=False) as c:
            row=c.execute('SELECT version FROM servers WHERE id=?',(sid,)).fetchone()
        if not row:raise HTTPException(409,'Дополнения доступны для арендованных серверов')
        core,version=row['version'].split(' ',1)
        loaders={'Paper':['paper','bukkit','spigot'],'Purpur':['purpur','paper','bukkit','spigot'],'Spigot':['spigot','bukkit'],'Fabric':['fabric'],'Forge':['forge'],'NeoForge':['neoforge']}.get(core,[])
        return version,loaders,('/plugins' if core in ('Paper','Purpur','Spigot') else '/mods')
    @api.post('/api/servers/{sid}/addons/install')
    def install(sid:str,data:Install,u=Depends(current)):
        srv=access(sid,u)
        version,loaders,folder=selection(sid)
        if not loaders:raise HTTPException(409,'Это ядро не поддерживает дополнения')
        if srv.snapshot()['state']!='offline':raise HTTPException(409,'Остановите сервер перед установкой')
        try:
            with httpx.Client(timeout=30,follow_redirects=False,headers={'User-Agent':'NexoraHost/0.1.0'}) as client:
                r=client.get('https://api.modrinth.com/v2/version/'+data.version_id);r.raise_for_status();v=r.json()
                if version not in v['game_versions'] or not set(loaders).intersection(v['loaders']):raise HTTPException(422,'Несовместимая версия дополнения')
                if any(d.get('dependency_type')=='required' for d in v.get('dependencies',[])):raise HTTPException(422,'Сначала установите обязательные зависимости вручную')
                f=next((f for f in v['files'] if f.get('primary')),None) or v['files'][0]
                name=f['filename'];url=urlsplit(f['url'])
                if not re.fullmatch(r'[A-Za-z0-9_.+ -]{1,180}\.jar',name) or url.scheme!='https' or url.netloc!='cdn.modrinth.com':raise HTTPException(422,'Недопустимый файл')
                buf=bytearray()
                with client.stream('GET',f['url']) as response:
                    response.raise_for_status()
                    for chunk in response.iter_bytes():
                        buf.extend(chunk)
                        if len(buf)>20*1024*1024:raise HTTPException(413,'Лимит 20 МиБ')
                if hashlib.sha512(buf).hexdigest()!=f['hashes']['sha512']:raise HTTPException(502,'Контрольная сумма не совпала')
            if not any(x['name']==folder[1:] and not x['is_file'] and not x['is_symlink'] for x in srv.files('/')):
                srv.post('/files/create-folder',json={'root':'/','name':folder[1:]})
            if any(x['name']==name for x in srv.files(folder)):raise HTTPException(409,'Файл уже существует')
            srv.post('/files/write',params={'file':folder+'/'+name},content=bytes(buf),headers={'Content-Type':'application/octet-stream'})
            return {'installed':name}
        except (httpx.HTTPError,ValueError,KeyError,IndexError):raise HTTPException(502,'Не удалось загрузить дополнение')
    def tick():
        with db.transaction(write=False) as c:
            rows=c.execute("SELECT p.* FROM backup_policy p JOIN servers s ON s.id=p.server_id WHERE p.next_at<=? AND s.state NOT IN ('expired','deleted')",(int(time.time()),)).fetchall()
        for row in rows:
            srv=managed.get(row['server_id'])
            if not srv:continue
            try:
                srv.create_backup('Nexora auto '+time.strftime('%Y-%m-%d %H:%M',time.gmtime()))
            except Exception:continue
            with db.transaction() as c:c.execute('UPDATE backup_policy SET next_at=? WHERE server_id=?',(int(time.time())+row['hours']*3600,row['server_id']))
    return tick
