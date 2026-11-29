"""Local script credentials and their Roborock sessions, encrypted with the bearer secret."""

import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Literal

from Crypto.Cipher import AES
from fastapi import Body, FastAPI, HTTPException, Request

from dusty.remember import LIFETIME


def account_key(session):
    identity = [session["email"].strip().casefold(), (session.get("user_data") or {}).get("uid"),
                session.get("base_url")]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def script_route(path):
    return path == "/api/devices" or path.startswith("/api/devices/") or path in {"/api/inbox", "/api/inbox/clear"}


class ApiTokens:
    def __init__(self, directory: Path):
        self.path = directory / "api-tokens.sqlite3"

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS tokens (
            id TEXT PRIMARY KEY, account TEXT NOT NULL, name TEXT NOT NULL,
            access TEXT NOT NULL, expires INTEGER NOT NULL, sealed BLOB NOT NULL)""")
        return db

    def create(self, session, name, access):
        key_id, secret = secrets.token_hex(8), secrets.token_urlsafe(32)
        account = account_key(session)
        expires = int(time.time()) + LIFETIME
        cipher = AES.new(hashlib.sha256(secret.encode()).digest(), AES.MODE_GCM, nonce=secrets.token_bytes(12))
        cipher.update(f"dusty-api-v1/{key_id}/{account}/{access}/{expires}".encode())
        payload, tag = cipher.encrypt_and_digest(json.dumps(session).encode())
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM tokens WHERE expires <= ?", (int(time.time()),))
            db.execute("INSERT INTO tokens VALUES (?, ?, ?, ?, ?, ?)",
                       (key_id, account, name, access, expires, cipher.nonce + tag + payload))
        return {"id": key_id, "name": name, "access": access, "expires": expires,
                "token": f"dusty_{key_id}.{secret}"}

    def resolve(self, header):
        match = re.fullmatch(r"Bearer dusty_([0-9a-f]{16})\.([A-Za-z0-9_-]{43})", header, re.IGNORECASE | re.ASCII)
        if not match or not self.path.exists():
            return None
        key_id, secret = match.groups()
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM tokens WHERE id=? AND expires>?", (key_id, int(time.time()))).fetchone()
        if row is None:
            return None
        data = row["sealed"]
        try:
            cipher = AES.new(hashlib.sha256(secret.encode()).digest(), AES.MODE_GCM, nonce=data[:12])
            cipher.update(f"dusty-api-v1/{key_id}/{row['account']}/{row['access']}/{row['expires']}".encode())
            session = json.loads(cipher.decrypt_and_verify(data[28:], data[12:28]))
        except (TypeError, ValueError):
            return None
        return row["access"], session

    def listing(self, account):
        if not self.path.exists():
            return []
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT id,name,access,expires FROM tokens WHERE account=? AND expires>? ORDER BY expires,id",
                (account, int(time.time())))]

    def revoke(self, account, key_id):
        if not self.path.exists():
            return False
        with closing(self.connect()) as db, db:
            return bool(db.execute("DELETE FROM tokens WHERE account=? AND id=?", (account, key_id)).rowcount)

    def on_account_change(self, keep=None):
        if self.path.exists():
            with closing(self.connect()) as db, db:
                db.execute("DELETE FROM tokens WHERE account IS NOT ? OR expires<=?", (keep, int(time.time())))


def register_token_settings(app: FastAPI, store, owner_session, lock):
    @app.get("/api/settings/tokens")
    async def list_tokens(request: Request):
        async with lock:
            return store.listing(account_key(owner_session(request)))

    @app.post("/api/settings/tokens", status_code=201)
    async def create_token(request: Request, name: str = Body(min_length=1, max_length=64),
                           access: Literal["read", "control"] = Body("read")):
        if not name.strip():
            raise HTTPException(422, "Enter a name for the token.")
        async with lock:
            return store.create(owner_session(request), name.strip(), access)

    @app.delete("/api/settings/tokens/{key_id}", status_code=204)
    async def revoke_token(request: Request, key_id: str):
        async with lock:
            if not store.revoke(account_key(owner_session(request)), key_id):
                raise HTTPException(404, "Token was already revoked or expired.")
