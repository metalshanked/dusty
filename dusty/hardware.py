"""Owner-operated diagnostics and native Roborock schedules."""

import asyncio
import base64
from dataclasses import replace
from contextlib import closing
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import logging
from pathlib import Path
import secrets
import sqlite3
from time import monotonic

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated, Literal
from roborock.protocols.camera_signaling import decode_ice_candidates, parse_ice_candidate
from roborock.exceptions import RoborockDeviceBusy, RoborockParsingException, RoborockTimeout, RoborockUnsupportedFeature
from roborock.roborock_typing import RoborockCommand
from roborock.data.camera import CameraQuality
from .camera_controls import CruiseError, ViewerControls, supports_pet_search
from .native import save_room_routine, rename_room, list_scene_details, room_template, scene_revision, tagged_rooms
from .workflows import days_from_cron


_LOGGER = logging.getLogger(__name__)


class CameraSignalError(Exception):
    """A playback failure with a fixed, safe-to-display explanation."""


class ScheduleChange(BaseModel):
    enabled: bool
    revision: str
    time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    days: list[Annotated[int, Field(ge=0, le=6)]] | None = Field(default=None, min_length=1, max_length=7)


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]


class RoomSelection(BaseModel):
    segment: int
    room_id: str


class RoomRename(RoomSelection):
    floor: int
    name: Name
    revision: str


class NewRoutine(BaseModel):
    floor: int
    name: Name
    source: int
    revision: str
    editing: bool = False
    rooms: list[RoomSelection] = Field(min_length=1, max_length=32)


class Observations(BaseModel):
    status: bool
    room_count: int | None = Field(default=None, ge=0)
    map_stage: Literal["untested", "requested", "decoded", "failed"]
    layout_matches: bool
    video_stage: Literal["untested", "connecting", "failed", "receiving frames", "closed without frames"]
    frames: int = Field(ge=0)
    observed_ms: int = Field(ge=0)
    first_frame_ms: int | None = Field(default=None, ge=0)
    motion_seen: bool
    stopped: bool
    reopened: bool


def store_report(record, directory=Path("/data")):
    with closing(sqlite3.connect(directory / "reports.sqlite3")) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute("INSERT INTO reports(payload) VALUES (?)", (json.dumps(record),))


def schedule_view(job):
    payload = json.dumps(job.as_dict(), sort_keys=True).encode()
    weekly = None
    if job.repeated:
        try:
            minute, hour, dom, month, dow = job.cron.split()
            if dom == month == "*" and 0 <= int(hour) <= 23 and 0 <= int(minute) <= 59:
                weekly = {"time":f"{int(hour):02}:{int(minute):02}",
                          "days":days_from_cron("*" if dow == "?" else dow)}
        except (ValueError, AttributeError):
            pass
    return {"id": job.id, "cron": job.cron, "enabled": job.enabled,
            "weekly":weekly, "revision": hashlib.sha256(payload).hexdigest()}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


async def probe(read):
    try:
        async with asyncio.timeout(22):
            return {"ok": True, "value": await read()}
    except TimeoutError:
        return {"ok": False, "reason": "Timed out waiting for Roborock."}
    except Exception as exc:
        # SDK exception messages can contain private request or response fields.
        return {"ok": False, "reason": f"Roborock request failed ({type(exc).__name__})."}


async def send_local_candidate(camera, candidate):
    # Browsers may emit an end-of-candidates marker for a transport.
    if candidate.get("candidate") == "":
        return
    parsed = parse_ice_candidate(candidate["candidate"], candidate.get("sdpMid"), candidate.get("sdpMLineIndex"))
    await asyncio.wait_for(camera.send_ice_candidate(parsed), 8)


async def remote_candidates(ws, camera, seen):
    # The pinned SDK expects a list in dev_ice. Saros can return "retry" here
    # while it is gathering candidates, both before and after the SDP answer.
    response = await asyncio.wait_for(camera.rpc_channel.send_command(RoborockCommand.GET_DEVICE_ICE), 8)
    envelope = response[0] if isinstance(response, list) and len(response) == 1 else response
    entries = envelope.get("dev_ice") if isinstance(envelope, dict) else envelope
    if entries == "retry":
        return
    try:
        candidates = decode_ice_candidates(response, ignore_invalid=True)
    except RoborockParsingException:
        raise CameraSignalError("The camera returned unreadable network connection details.") from None
    for candidate in candidates:
        item = candidate.to_signaling_dict()
        key = tuple(item.items())
        if key not in seen:
            seen.add(key)
            await ws.send_json({"candidate": item})


async def preview_answer(ws, camera, seen):
    async def poll():
        while True:
            try:
                answer = await camera.get_sdp_answer()
            except RoborockParsingException:
                raise CameraSignalError("The camera returned an unreadable video answer.") from None
            if answer is not None:
                return answer
            await remote_candidates(ws, camera, seen)
            await asyncio.sleep(0.6)

    answer = asyncio.create_task(poll())
    inbound = asyncio.create_task(ws.receive_json())
    try:
        while True:
            done, _ = await asyncio.wait((answer, inbound), return_when=asyncio.FIRST_COMPLETED)
            if inbound in done:
                msg = inbound.result()
                if msg.get("type") == "stop":
                    return None
                if "candidate" in msg:
                    await send_local_candidate(camera, msg["candidate"])
                else:
                    raise ValueError("Expected a camera network candidate")
            if answer in done:
                return answer.result()
            inbound = asyncio.create_task(ws.receive_json())
    finally:
        for task in (answer, inbound):
            task.cancel()
        await asyncio.gather(answer, inbound, return_exceptions=True)


def register_hardware(app: FastAPI, service, controller, owns_session, data_dir=Path("/data")):
    active_cameras = set()

    @app.get("/hardware")
    async def hardware_page():
        return FileResponse(Path(__file__).resolve().parents[1] / "static" / "hardware.html")

    @app.get("/device-tools")
    async def device_tools_page():
        return FileResponse(Path(__file__).resolve().parents[1] / "static" / "device-tools.html")

    @app.post("/api/devices/{device_id}/report")
    async def report(device_id: str, obs: Observations):
        device = (await controller(device_id)).device
        record = {"tested_at": now(), "model": device.product.model, "firmware": device.device_info.fv,
                  "region": service.region, "python_roborock": version("python-roborock"), **obs.model_dump(),
                  "map_pass": obs.map_stage == "decoded" and obs.layout_matches,
                  "video_pass": obs.video_stage == "receiving frames" and obs.frames > 1 and obs.observed_ms >= 10000
                  and obs.motion_seen and obs.stopped and obs.reopened}
        await asyncio.to_thread(store_report, record, data_dir)
        return record

    async def camera_overview(device):
        p = device.v1_properties
        async def status():
            await p.status.refresh()
            return {"battery": p.status.battery, "state": getattr(p.status.state, "name", None)}
        return {"model": device.product.model, "firmware": device.device_info.fv,
                "camera": p.camera is not None, "status": await probe(status)}

    @app.get("/api/devices/{device_id}/camera-info")
    async def camera_info(device_id: str):
        return await camera_overview((await controller(device_id)).device)

    @app.get("/api/devices/{device_id}/native")
    async def native(device_id: str):
        ctrl = await controller(device_id)
        device = ctrl.device
        p = device.v1_properties
        api, user = service.account()

        async def rooms():
            await p.rooms.refresh()
            labels = await service.read_room_names(device)
            ctrl._room_names = {r.segment_id: labels.get(r.iot_id, r.name) for r in p.rooms.rooms or []}
            return [{"segment": r.segment_id, "room_id": r.iot_id, "name": ctrl._room_names[r.segment_id]}
                    for r in p.rooms.rooms or []]

        async def floors():
            await p.maps.refresh()
            return [f.name or f"Floor {f.map_flag}" for f in p.maps.map_info or []]

        async def routines():
            return [{"id": r["id"], "name": r["name"], "template": bool(room_template(r, device_id)), "revision": scene_revision(r)}
                    for r in await list_scene_details(api, user, device_id)]

        async def schedules():
            return [schedule_view(job) for job in await api.get_schedules(user, device_id)]

        results = await camera_overview(device)
        for name, read in (("rooms", rooms), ("floors", floors),
                           ("routines", routines), ("schedules", schedules)):
            results[name] = await probe(read)
        return {"region": service.region,
                "floor": p.status.current_map if results["status"]["ok"] else None, "library": version("python-roborock"),
                "fetched": now(), **results}

    @app.get("/api/devices/{device_id}/room-name")
    async def room_name_target(device_id: str, floor: int, segment: int):
        ctrl = await controller(device_id)
        p = ctrl.device.v1_properties
        async with ctrl.write_lock, asyncio.timeout(20):
            await p.status.refresh()
            ctrl._require_editable()
            if p.status.current_map != floor:
                raise HTTPException(409, "The active floor changed. Choose the room again.")
            rows = tagged_rooms(await p.command.send(RoborockCommand.GET_ROOM_MAPPING))
            if segment not in rows:
                raise HTTPException(409, "Roborock has no editable room assignment for this area.")
        return {"room_id": rows[segment][0]}

    @app.post("/api/devices/{device_id}/room-name")
    async def room_name(device_id: str, request: RoomRename):
        ctrl = await controller(device_id)
        if request.name.startswith(("[", "{")):
            raise HTTPException(422, "Choose a room name beginning with a letter or number.")
        async with ctrl.write_lock, asyncio.timeout(50):
            await ctrl.check_edit_revision(request.revision)
            await rename_room(service, ctrl, request.segment, request.room_id, request.floor, request.name)
        return {"confirmed": True}

    @app.post("/api/devices/{device_id}/routines")
    async def add_routine(device_id: str, request: NewRoutine):
        ctrl = await controller(device_id)
        selected = [(r.segment, r.room_id) for r in request.rooms]
        if len({r[0] for r in selected}) != len(selected):
            raise HTTPException(422, "Select each room once.")
        async with ctrl.write_lock, asyncio.timeout(55):
            return await save_room_routine(service, ctrl, request.source, selected, request.floor, request.name,
                                           request.revision, request.editing)

    @app.post("/api/devices/{device_id}/fresh-map")
    async def fresh_map(device_id: str):
        p = (await controller(device_id)).device.v1_properties

        async def image():
            await p.map_content.refresh()
            data = p.map_content.image_content
            if not data or not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("No decoded PNG")
            return base64.b64encode(data).decode("ascii")

        result = await probe(image)
        return {"fetched": now(), **result}

    @app.post("/api/devices/{device_id}/schedules/{job_id}")
    async def change_schedule(device_id: str, job_id: int, change: ScheduleChange):
        ctrl = await controller(device_id)
        api, user = service.account()
        async with ctrl.write_lock, asyncio.timeout(40):
            jobs = await api.get_schedules(user, device_id)
            job = next((item for item in jobs if item.id == job_id), None)
            if job is None or schedule_view(job)["revision"] != change.revision:
                raise HTTPException(409, "This schedule changed in Roborock. Refresh before editing.")
            updated = replace(job, enabled=change.enabled)
            if change.time is not None or change.days is not None:
                if not change.time or not change.days or schedule_view(job)["weekly"] is None:
                    raise HTTPException(422, "Choose a weekly schedule, a time and at least one weekday.")
                hour, minute = map(int, change.time.split(":"))
                updated.cron = f"{minute} {hour} * * " + ",".join(str(d) for d in sorted(set(change.days)))
            await api.update_job(user, device_id, updated)
            latest = await api.get_schedules(user, device_id)
            saved = next((item for item in latest if item.id == job_id), None)
            if (saved is None or saved.enabled != change.enabled or saved.param != updated.param
                    or saved.repeated != updated.repeated or schedule_view(saved)["weekly"] != schedule_view(updated)["weekly"]
                    or (schedule_view(updated)["weekly"] is None and saved.cron != updated.cron)):
                raise HTTPException(409, "Roborock has not confirmed the update. Refresh before retrying.")
            return schedule_view(saved)

    @app.websocket("/api/devices/{device_id}/preview")
    async def preview(ws: WebSocket, device_id: str):
        origin_scheme = "https" if ws.scope["scheme"] == "wss" else "http"
        if not owns_session(ws) or ws.headers.get("origin") != f"{origin_scheme}://{ws.headers.get('host')}":
            await ws.close(code=1008)
            return
        await ws.accept()
        if device_id in active_cameras:
            await ws.send_json({"error": "A camera test is already open for this vacuum."})
            await ws.close()
            return
        active_cameras.add(device_id)
        camera = None
        viewer = None
        seen = set()
        started = False
        stage = "opening the selected vacuum"
        try:
            await ws.send_json({"progress": "Connecting to your vacuum…"})
            ctrl = await asyncio.wait_for(controller(device_id), 12)
            camera = ctrl.device.v1_properties.camera
            if camera is None:
                await ws.send_json({"error": "This device does not expose the SDK camera interface."})
                return
            async with asyncio.timeout(45):
                start = await ws.receive_json()
                if start.get("type") == "stop":
                    return
                digits = start.pop("pin", "")
                stage = "checking the remote-viewing PIN"
                await ws.send_json({"progress": "Checking your Remote Viewing unlock…"})
                await camera.check_password(digits)
                stage = "starting the robot preview"
                await ws.send_json({"phase": "unlocked", "progress": "Unlock accepted. Opening the camera…"})
                quality = CameraQuality(start.get("quality", "HD"))
                await camera.start_preview(secrets.token_hex(4), digits, quality)
                started = True
                viewer = ViewerControls(ctrl)
                del digits
                stage = "getting the robot's media connection settings"
                relay = await camera.get_turn_server()
                await ws.send_json({"iceServer": relay.as_dict(), "petSearch": supports_pet_search(ctrl.device)})
                stage = "exchanging the browser offer"
                offer = await ws.receive_json()
                if offer.get("type") == "stop":
                    return
                if not isinstance(offer.get("sdp"), str) or len(offer["sdp"]) > 100000:
                    raise ValueError("Invalid offer")
                await camera.send_sdp_offer(offer["sdp"])
                stage = "waiting for the robot's video answer"
                await ws.send_json({"progress": "Waiting for the vacuum to answer the video request…"})
                answer = await preview_answer(ws, camera, seen)
                if answer is None:
                    return
                await ws.send_json({"answer": {"type": answer.type, "sdp": answer.sdp}})

            stage = "connecting the video stream"
            deadline = monotonic() + 35
            connected = False
            first_frame = False
            last_poll = 0.0
            while True:
                # The browser sends a heartbeat every three seconds. A missing tab
                # releases the preview even when the OS never sends a close frame.
                async with asyncio.timeout(14):
                    msg = await ws.receive_json()
                if msg.get("type") == "stop":
                    break
                if not connected and monotonic() > deadline:
                    raise TimeoutError("Media negotiation expired")
                if not owns_session(ws) or service._controllers.get(device_id) is not ctrl:
                    break
                if msg.get("type") == "first_frame" and not first_frame:
                    first_frame = True
                    _LOGGER.info("Camera viewer decoded its first video frame")
                if msg.get("candidate"):
                    await send_local_candidate(camera, msg["candidate"])
                if msg.get("type") == "control":
                    response = {"ack": msg.get("id")}
                    action = msg.get("action")
                    try:
                        if not connected:
                            raise ValueError("Video is not connected")
                        result = await asyncio.wait_for(viewer.apply(action, msg.get("value")), 18 if action == "cruise" else 8)
                        if result is not None:
                            response["result"] = result
                    except CruiseError as exc:
                        response["controlError"] = str(exc)
                    except Exception as exc:
                        if action != "quality":
                            response["controlError"] = "The vacuum could not confirm this camera control."
                        elif isinstance(exc, RoborockUnsupportedFeature):
                            response["controlError"] = "The vacuum reports that live quality switching is unavailable."
                        elif isinstance(exc, (TimeoutError, RoborockTimeout)):
                            response["controlError"] = "The vacuum did not answer the quality request in time."
                        else:
                            response["controlError"] = "The vacuum did not confirm the requested quality."
                    await ws.send_json(response)
                connected = bool(msg.get("connected", connected))
                if not connected and monotonic() - last_poll >= 0.6:
                    last_poll = monotonic()
                    await remote_candidates(ws, camera, seen)
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            try:
                _LOGGER.warning("Camera setup stopped at %s (%s)", stage, type(exc).__name__)
                if isinstance(exc, CameraSignalError):
                    message = "Unlock accepted. " + str(exc) + " Close any other live view, then unlock here to retry."
                elif isinstance(exc, RoborockDeviceBusy):
                    message = "The vacuum is busy. Close any other live view and try again."
                elif stage == "checking the remote-viewing PIN":
                    message = "The vacuum did not confirm the unlock. Check the pattern or PIN you use for Remote Viewing in the Roborock app, then try again."
                elif stage == "starting the robot preview" and start.get("quality") == "FHD":
                    message = "Unlock accepted. The vacuum could not open a Full HD preview. Select HD and unlock again."
                elif stage == "waiting for the robot's video answer" and isinstance(exc, TimeoutError):
                    message = "Unlock accepted, but the vacuum did not answer the video request. Close any other camera viewer and try again."
                elif stage in {"starting the robot preview", "getting the robot's media connection settings",
                               "exchanging the browser offer", "waiting for the robot's video answer", "connecting the video stream"}:
                    message = "Unlock accepted. The video connection stopped while " + stage + ". Close any other live view, then try again."
                else:
                    message = "Could not open the camera. Check the vacuum's connection and try again."
                await ws.send_json({"error": message})
            except (RuntimeError, OSError):
                pass
        finally:
            stopped = False
            try:
                if viewer:
                    await viewer.close()
                if started:
                    await asyncio.wait_for(camera.stop_preview(), 8)
                    stopped = True
            except Exception:
                pass
            finally:
                active_cameras.discard(device_id)
            try:
                await ws.send_json({"stopped": stopped})
                await ws.close()
            except (RuntimeError, OSError):
                pass
