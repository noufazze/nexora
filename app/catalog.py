"""Release catalog. Only advertise combinations with a configured egg."""
import os, time, json, re
import httpx
from fastapi import HTTPException
from functools import lru_cache

CORES={'Vanilla':'https://piston-meta.mojang.com/mc/game/version_manifest_v2.json','Paper':'https://api.papermc.io/v2/projects/paper','Purpur':'https://api.purpurmc.org/v2/purpur','Fabric':'https://meta.fabricmc.net/v2/versions/game'}

def profiles():
    try:return json.loads(os.getenv('NEXORA_EGG_PROFILES','{}'))
    except ValueError:return {}

@lru_cache(maxsize=32)
def releases(core,bucket):
    url=CORES.get(core)
    if not url:return []
    try:
        r=httpx.get(url,timeout=5,headers={'User-Agent':'NexoraHost/0.1.0'},follow_redirects=False);r.raise_for_status();d=r.json()
        if core=='Vanilla':return [v['id'] for v in d['versions'] if v['type']=='release']
        if core=='Fabric':return [v['version'] for v in d if v['stable']]
        return d['versions'][::-1]
    except (httpx.HTTPError,ValueError,KeyError,TypeError):return []

def versions():
    out=[]
    for core,p in profiles().items():
        if core not in (*CORES,'Forge','NeoForge','Spigot'):continue
        vs=releases(core,int(time.time()/3600)) or p.get('versions',[])
        if p.get('versions'):vs=[v for v in vs if v in p['versions']]
        out.extend(core+' '+v for v in vs if isinstance(v,str) and re.fullmatch(r'\d+(?:\.\d+){1,2}',v) and str(java_for(v)) in p.get('images',{}))
    return list(dict.fromkeys(out))

def java_for(v):
    n=tuple(map(int,v.split('.')))+(0,0)
    if n[0]>=26:return 25
    if n[:3]>=(1,20,5):return 21
    if n[:2]>=(1,18):return 17
    if n[:2]>=(1,17):return 16
    return 8

def configured_payload(selection):
    core,v=selection.split(' ',1);p=profiles().get(core)
    if not p or selection not in versions():raise HTTPException(422,'Ядро или версия не настроены')
    image=p.get('images',{}).get(str(java_for(v)))
    if not image:raise HTTPException(422,'Для версии не настроен образ Java')
    env=dict(p['environment']);env[p['version_variable']]=v
    return {'egg':int(p['egg']),'docker_image':image,'startup':p['startup'],'environment':env}
