from app.config import load_env
load_env()
import asyncio
import uvicorn
from app.main import create_app
from app.miniapp import public_origin
from urllib.parse import urlsplit

async def main():
    origin = public_origin()
    if not origin:
        raise RuntimeError("Set NEXORA_MINIAPP_ORIGIN first")
    host = urlsplit(origin).netloc.encode("ascii")
    app = create_app()
    async def public_app(scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return
        headers = scope.get("headers", [])
        if [v for k,v in headers if k == b"host"] != [host]:
            if scope["type"] == "websocket":
                await send({"type":"websocket.close", "code":1008})
            else:
                await send({"type":"http.response.start", "status":403, "headers":[]})
                await send({"type":"http.response.body", "body":b"Forbidden"})
            return
        scope = dict(scope, scheme="wss" if scope["type"] == "websocket" else "https")
        await app(scope, receive, send)
    local = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8000, proxy_headers=False))
    public = uvicorn.Server(uvicorn.Config(public_app, host="127.0.0.1", port=8001, proxy_headers=False, lifespan="off"))
    # Run the shared application lifespan only on the local listener.
    async def serve_public():
        while not local.started and not local.should_exit:
            await asyncio.sleep(.1)
        if local.started:
            await public.serve()
    await asyncio.gather(local.serve(), serve_public())

if __name__ == "__main__":
    asyncio.run(main())
