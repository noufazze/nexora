"""Loopback-only VirtualBox forwarding for the Windows local lab."""
import os, subprocess, re
from pathlib import Path

def forward(port):
    if os.name != 'nt' or os.getenv('PTERO_PUBLIC_HOST') != '127.0.0.1' or os.getenv('NEXORA_AUTO_PORTS','0') != '1': return None
    if not isinstance(port,int) or not 25565 <= port <= 25575: return 'Порт вне локального диапазона 25565–25575'
    exe=Path(os.getenv('ProgramFiles',r'C:\Program Files'))/'Oracle'/'VirtualBox'/'VBoxManage.exe'
    vm=os.getenv('NEXORA_VM','nexora')
    try:
        def run(*args): return subprocess.run([str(exe),*args],capture_output=True,text=True,timeout=10)
        info=run('showvminfo',vm,'--machinereadable')
        if info.returncode: return 'Не удалось проверить VirtualBox'
        for rule in re.findall(r'^Forwarding\(\d+\)="([^"]+)"',info.stdout,re.M):
            fields=rule.split(',')
            if len(fields)==6 and fields[1]=='tcp' and fields[3]==str(port):
                return None if fields[2]=='127.0.0.1' and fields[5]==str(port) and fields[4] in ('','10.0.2.15') else 'Конфликт правила NAT'
        r=run('controlvm',vm,'natpf1',f'nexora-{port},tcp,127.0.0.1,{port},,{port}')
        return None if r.returncode==0 else 'Не удалось добавить правило NAT'
    except (OSError,subprocess.SubprocessError): return 'VirtualBox недоступен; проверьте проброс вручную'
