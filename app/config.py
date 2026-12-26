import os
from pathlib import Path
def load_env():
    path=Path(__file__).resolve().parents[1]/".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.lstrip().startswith("#") and "=" in line:
                key,value=line.split("=",1)
                if key.strip() in {"BOT_TOKEN","BOT_USERNAME","NEXORA_DB","NEXORA_MC_DIR","NEXORA_JAVA","NEXORA_MC_OWNER","PTERO_URL","PTERO_CLIENT_KEY","PTERO_OWNER","PTERO_SERVERS","PTERO_WINGS_ORIGIN","PTERO_APPLICATION_KEY","PTERO_NODE_ID","PTERO_PUBLIC_HOST","NEXORA_AUTO_PORTS","NEXORA_VM","NEXORA_EGG_PROFILES","NEXORA_MINIAPP_ORIGIN","NEXORA_TEST_TG_ID"}:os.environ.setdefault(key.strip(),value.strip())
