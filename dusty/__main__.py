import asyncio
import logging
import os

import uvicorn

from server import create_app
from .lan import IDENTITY, check_identity, lan_address

if __name__ == "__main__":
    logging.basicConfig()
    logging.getLogger("dusty.hardware").setLevel(logging.INFO)
    os.umask(0o077)
    if ip := os.environ.get("DUSTY_LAN_IP"):
        from hypercorn.asyncio import serve
        from hypercorn.config import Config

        check_identity(lan_address(ip))
        config = Config()
        config.bind = ["0.0.0.0:8766"]
        config.insecure_bind = ["0.0.0.0:8765"]
        config.certfile = str(IDENTITY / "server.crt")
        config.keyfile = str(IDENTITY / "server.key")
        config.accesslog = None
        asyncio.run(serve(create_app(), config))
    else:
        uvicorn.run(create_app(), host="0.0.0.0", port=8765, access_log=False)
