"""One browser holds the key to its remembered Roborock sign-in."""

import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path

from Crypto.Cipher import AES


LIFETIME = 90 * 24 * 60 * 60
VERSION = b"Dusty remembered session v1\0"


class RememberedSession:
    def __init__(self, path: Path):
        self.path = path

    def save(self, token: str, session: dict) -> int:
        expires = int(time.time()) + LIFETIME
        nonce = secrets.token_bytes(12)
        key = hashlib.sha256(VERSION + token.encode("ascii")).digest()
        cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
        cipher.update(VERSION)
        content, tag = cipher.encrypt_and_digest(json.dumps([expires, session]).encode())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as output:
            temp = Path(output.name)
        try:
            with temp.open("wb") as output:
                output.write(VERSION + nonce + tag + content)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temp, self.path)
        finally:
            temp.unlink(missing_ok=True)
        return expires

    def load(self, token: str):
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return None
        if not raw.startswith(VERSION):
            return None
        payload = raw[len(VERSION):]
        try:
            key = hashlib.sha256(VERSION + token.encode("ascii")).digest()
            cipher = AES.new(key, AES.MODE_GCM, nonce=payload[:12])
            cipher.update(VERSION)
            expires, session = json.loads(cipher.decrypt_and_verify(payload[28:], payload[12:28]))
        except (ValueError, TypeError):
            return None
        if expires <= time.time():
            self.clear()
            return None
        return expires, session

    def clear(self):
        self.path.unlink(missing_ok=True)
