"""Clear the account's Message Center using the Android app's inbox requests."""

import asyncio
import hashlib
import json

from fastapi import Body, HTTPException

from dusty.native import cloud_write


PAGE_SIZE = 20  # Size used by the mobile Message Center.
DEVICE_TYPES = ("NOTIFICATION", "WARNING")


async def inbox_get(api, user, path, params=None):
    request = api._rriot_request(user, path, params=params)
    reply = await request.request("GET", path, params=params)
    if not isinstance(reply, dict) or reply.get("success") is not True or "result" not in reply:
        raise HTTPException(502, "Roborock could not list the account inbox.")
    return reply["result"]


async def category_ids(api, user, kind, duid=None):
    ids = set()
    offset = 0
    while True:
        params = {"offset": str(offset), "limit": str(PAGE_SIZE), "type": kind}
        if duid is not None:
            params["duid"] = duid
        page = await inbox_get(api, user, "/user/inbox", params)
        rows = page.get("list") if isinstance(page, dict) else None
        if not isinstance(rows, list):
            raise HTTPException(502, "Roborock returned an unrecognized inbox page.")
        page_ids = set()
        for row in rows:
            mid = row.get("id") if isinstance(row, dict) else None
            if type(mid) not in (str, int) or not str(mid).strip():
                raise HTTPException(502, "Roborock returned a message without a usable ID.")
            page_ids.add(str(mid))
        if len(page_ids) != len(rows) or ids.intersection(page_ids):
            raise HTTPException(409, "The inbox changed during paging. Open Clear all again.")
        ids.update(page_ids)
        if len(rows) < PAGE_SIZE:
            return ids
        offset += len(rows)


async def message_ids(service):
    api, user = service.account()
    latest = await inbox_get(api, user, "/user/inbox/latest/detail")
    if latest is None:
        latest = []
    if not isinstance(latest, list) or any(not isinstance(row, dict) for row in latest):
        raise HTTPException(502, "Roborock could not identify the inbox categories.")
    devices = {device["duid"] for device in await service.devices()}
    for row in latest:
        if row.get("trigger") in DEVICE_TYPES:
            if not isinstance(row.get("duid"), str) or not row["duid"]:
                raise HTTPException(502, "Roborock could not identify a device inbox.")
            devices.add(row["duid"])
    ids = await category_ids(api, user, "SYSTEM")
    ids.update(await category_ids(api, user, "SHARE"))
    for duid in sorted(devices):
        for kind in DEVICE_TYPES:
            ids.update(await category_ids(api, user, kind, duid))
    return ids


def summary(ids):
    revision = hashlib.sha256(json.dumps(sorted(ids)).encode()).hexdigest()
    return {"count": len(ids), "revision": revision}


async def clear_messages(service, revision):
    targets = await message_ids(service)
    if summary(targets)["revision"] != revision:
        raise HTTPException(409, "The inbox changed. Select Clear all to review the new count.")
    if not targets:
        return {"cleared": 0, "remaining": 0}

    api, user = service.account()
    ordered = sorted(targets)
    try:
        for start in range(0, len(ordered), PAGE_SIZE):
            await cloud_write(api, user, "POST", "/user/inbox/delete", body=ordered[start:start + PAGE_SIZE])
        remaining = await message_ids(service)
    except Exception as exc:
        raise HTTPException(502, "Could not verify the deletion. Some messages may have cleared. Select Clear all to check the inbox again.") from exc
    outstanding = len(targets & remaining)
    if outstanding:
        raise HTTPException(409, f"Roborock still lists {outstanding} of the selected messages. Select Clear all to check again.")
    return {"cleared": len(targets), "remaining": len(remaining)}


def register_inbox(app, service):
    clear_lock = asyncio.Lock()

    @app.get("/api/inbox")
    async def inbox_preview():
        return summary(await message_ids(service))

    @app.post("/api/inbox/clear")
    async def clear(revision: str = Body(..., embed=True, pattern=r"^[0-9a-f]{64}$")):
        async with clear_lock:
            return await clear_messages(service, revision)
