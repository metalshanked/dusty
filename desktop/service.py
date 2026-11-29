"""Private backend owned by one Dusty desktop window."""

import asyncio
import hmac
import json
import os
from pathlib import Path
import socket
import ssl
import sys
import threading
from http.cookies import SimpleCookie, CookieError

# The bundled interpreter runs in isolated mode. Import only the packaged app and dependencies.
ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / "deps")]

import uvicorn


def private_app(app, secret):
    from dusty.api_tokens import script_route

    async def protected(scope, receive, send):
        if scope["type"] in {"http", "websocket"}:
            if (scope["type"] == "http" and script_route(scope["path"])
                    and any(k == b"authorization" and v.lower().startswith(b"bearer ") for k, v in scope["headers"])):
                # The shared API verifies the bearer credential and its permissions.
                return await app(scope, receive, send)
            cookies = SimpleCookie()
            try:
                for key, value in scope["headers"]:
                    if key == b"cookie":
                        cookies.load(value.decode("latin1"))
            except CookieError:
                cookies.clear()
            credential = cookies.get("dusty_window")
            if not credential or not hmac.compare_digest(credential.value.encode(), secret):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await send({"type": "http.response.start", "status": 403, "headers": []})
                    await send({"type": "http.response.body", "body": b"Open Dusty to connect."})
                return
        await app(scope, receive, send)
    return protected


async def main():
    config = json.loads(sys.stdin.buffer.readline())
    secret = config["secret"].encode("ascii")
    data = Path(config["data"])
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.environ.pop("DUSTY_LAN_IP", None)
    if not ssl.get_default_verify_paths().cafile and "SSL_CERT_FILE" not in os.environ:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()
    # aiohttp constructs its TLS context during import.
    from server import create_app
    app = private_app(create_app(data), secret)
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning", timeout_graceful_shutdown=6))
    loop = asyncio.get_running_loop()

    def watch_parent():
        sys.stdin.buffer.read(1)  # EOF on normal quit or if the desktop process dies.
        loop.call_soon_threadsafe(setattr, server, "should_exit", True)

    threading.Thread(target=watch_parent, daemon=True).start()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", 48765))
        except OSError:
            listener.bind(("127.0.0.1", 0))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started and not task.done():
            await asyncio.sleep(0.05)
        if server.started:
            print(listener.getsockname()[1], flush=True)
        await task


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
