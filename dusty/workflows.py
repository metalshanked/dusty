"""Native room workflows and recurring TIMER triggers used by the mobile app."""

import asyncio
import copy
import json
import re
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from roborock.exceptions import RoborockException
from roborock.roborock_typing import RoborockCommand as Cmd
from roborock.web_api._hawk import _compact_json

from .native import cloud_write, list_scene_details, scene_revision


def conflict(message):
    raise HTTPException(409, message)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Room(Input):
    segment: int
    room_id: str


class Step(Input):
    original: int | None = Field(default=None, ge=0)
    rooms: list[Room] = Field(min_length=1, max_length=32)
    fan_power: int | None = None
    water_box_mode: int | None = None
    mop_mode: int | None = None
    repeat: int | None = Field(default=None, ge=0, le=3)


class Timer(Input):
    original: int | None = Field(default=None, ge=0)
    time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)
    timezone: str = Field(min_length=1, max_length=100)
    enabled: bool

    @model_validator(mode="after")
    def valid_calendar(self):
        try:
            ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError(
                "Enter an IANA time zone such as America/New_York."
            ) from None
        if len(set(self.days)) != len(self.days):
            raise ValueError("Select each weekday once.")
        return self


class Workflow(Input):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)
    ]
    revision: str | None = None
    enabled: bool | None = None
    floor: int | None = None
    steps: list[Step] | None = Field(default=None, min_length=1, max_length=32)
    timers: list[Timer] | None = Field(default=None, max_length=32)


MODES = {
    "fan_power": "fan_speed_mapping",
    "water_box_mode": "water_mode_mapping",
    "mop_mode": "mop_route_mapping",
}
CUSTOM = {"fan_power": 106, "water_box_mode": 204, "mop_mode": 302}


def modes(status):
    return {
        key: {
            int(k): str(v)
            for k, v in (getattr(status, attr, {}) or {}).items()
            if int(k) >= 0 and int(k) != CUSTOM[key]
        }
        for key, attr in MODES.items()
    }


def obj(value):
    value = json.loads(value) if isinstance(value, str) else value
    if not isinstance(value, dict):
        raise TypeError("Expected a native object")
    return value


def packed(old, new):
    return new if isinstance(old, dict) else _compact_json(new)


def days_from_cron(field):
    if field == "*":
        return list(range(7))
    days = set()
    for part in field.split(","):
        if not re.fullmatch(r"[0-7](?:-[0-7])?", part):
            raise ValueError("Unsupported weekday")
        ends = list(map(int, part.split("-")))
        if ends[0] > ends[-1]:
            raise ValueError("Unsupported weekday range")
        days.update(day % 7 for day in range(ends[0], ends[-1] + 1))
    return sorted(days)


def timer_view(trigger, index):
    if trigger["type"] != "TIMER":
        raise ValueError("Different trigger")
    timer = obj(trigger["param"])
    minute, hour, dom, month, dow = timer["cron"].split()
    if (
        not minute.isdecimal()
        or not hour.isdecimal()
        or dom != "*"
        or month != "*"
        or timer.get("repeated") is not True
        or timer.get("type", "NORMAL") != "NORMAL"
    ):
        raise ValueError("Different recurrence")
    return Timer(
        original=index,
        time=f"{int(hour):02}:{int(minute):02}",
        days=days_from_cron(dow),
        timezone=timer["timeZoneId"],
        enabled=timer.get("enabled", True),
    ).model_dump()


def step_view(step, index, duid):
    command = obj(step["param"])
    if (
        step["type"] != "CMD"
        or step["entityId"] != duid
        or command["method"] != "do_scenes_segments"
    ):
        raise ValueError("Different action")
    (group,) = command["params"]["data"]
    if (
        group.get("region_num")
        or group.get("new_segments")
        or group.get("new_zones")
        or group.get("zones")
        or not group["segs"]
        or any(set(s) != {"sid"} for s in group["segs"])
    ):
        raise ValueError("Complex room profile")
    return {
        "original": index,
        "floor": group["map_flag"],
        "rooms": [s["sid"] for s in group["segs"]],
        **{k: group.get(k) for k in (*MODES, "repeat")},
    }


def bounded_views(fn, values):
    try:
        return [fn(v, i) for i, v in enumerate(values)]
    except (TypeError, KeyError, ValueError, AttributeError):
        return None


def view(scene, duid):
    record = {
        "id": scene["id"],
        "name": scene["name"],
        "enabled": scene.get("enabled", True),
        "revision": scene_revision(scene),
        "steps": None,
        "timers": None,
    }
    try:
        param = obj(scene["param"])
        action = param["action"]
        items = action["items"]
        if (
            scene.get("type") != "WORKFLOW"
            or action["type"] != "S"
            or not isinstance(items, list)
            or not items
            or any(item.get("entityId") != duid for item in items)
            or param.get("matchType", "NONE") != "NONE"
        ):
            return record
        record["steps"] = bounded_views(lambda step, i: step_view(step, i, duid), items)
        if isinstance(param.get("triggers"), list):
            record["timers"] = bounded_views(timer_view, param["triggers"])
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return record


def original_for(index, old, used):
    if index is None:
        return None
    if index >= len(old) or index in used:
        conflict("The selected row changed. Refresh and try again.")
    used.add(index)
    return old[index]


def update_timers(requested, old):
    result, used = [], set()
    for timer in requested:
        original = original_for(timer.original, old, used)
        trigger = (
            copy.deepcopy(original)
            if original
            else {"type": "TIMER", "name": "TIMER", "entityId": ""}
        )
        nested = obj(trigger["param"]).copy() if original else {"type": "NORMAL"}
        hour, minute = map(int, timer.time.split(":"))
        weekdays = ",".join(str(d) for d in sorted(timer.days))
        nested.update(
            cron=f"{minute} {hour} * * {weekdays}",
            timeZoneId=timer.timezone,
            repeated=True,
            enabled=timer.enabled,
        )
        trigger["param"] = packed(trigger.get("param"), nested)
        result.append(trigger)
    return result


async def inventory(service, device):
    p = device.v1_properties
    await p.status.refresh()
    await p.rooms.refresh()
    names = await service.read_room_names(device)
    rooms = [
        {
            "segment": r.segment_id,
            "room_id": r.iot_id,
            "name": names.get(r.iot_id) or r.name,
        }
        for r in p.rooms.rooms or []
    ]
    return {"floor": p.status.current_map, "rooms": rooms, "modes": modes(p.status)}


def group_for(original, device_id):
    if original:
        action = copy.deepcopy(original)
        command = obj(action["param"])
        return action, command, command["params"]["data"][0]
    group = {"clean_order_mode": 1, "region_num": 0}
    command = {
        "method": "do_scenes_segments",
        "params": {"source": 101, "data": [group]},
    }
    return {"type": "CMD", "entityId": device_id, "finishDpIds": [130]}, command, group


async def update_steps(service, device, requested, old, floor):
    data = await inventory(service, device)
    rooms = {r["segment"]: r for r in data["rooms"]}
    if floor is None or floor != data["floor"]:
        conflict("The active floor changed. Refresh before saving room steps.")
    actions, used, registrations = [], set(), []
    for i, step in enumerate(requested, 1):
        original = original_for(step.original, old, used)
        action, command, group = group_for(original, device.duid)
        if original and group["map_flag"] != floor:
            conflict("Switch to the routine's floor before changing its steps.")
        segs = [{"sid": r.segment} for r in step.rooms]
        if len({r.segment for r in step.rooms}) != len(step.rooms) or any(
            rooms.get(r.segment, {}).get("room_id") != r.room_id for r in step.rooms
        ):
            conflict("A selected room changed. Refresh before saving.")
        for key in MODES:
            value = getattr(step, key)
            if value == group.get(key):
                continue
            if value not in data["modes"][key]:
                raise HTTPException(
                    422, "Choose cleaning settings advertised by this vacuum."
                )
            group[key] = value
            if key == "mop_mode":
                group["mop_template_id"] = value
        if not original and any(
            getattr(step, key) is None for key in MODES if data["modes"][key]
        ):
            raise HTTPException(422, "Choose cleaning settings for each new step.")
        if not original and (
            step.repeat not in (1, 2) or not any(data["modes"].values())
        ):
            raise HTTPException(
                422,
                "Refresh the vacuum's cleaning settings and select the number of passes.",
            )
        if step.repeat != group.get("repeat") and step.repeat not in (1, 2):
            raise HTTPException(422, "Choose one or two passes for each step.")
        if step.repeat is not None:
            group["repeat"] = step.repeat
        if not original or group.get("segs") != segs:
            registrations.append((group, segs))
            action["name"] = ", ".join(rooms[r.segment]["name"] for r in step.rooms)
        action["id"] = command["id"] = i
        actions.append((action, command))

    for group, segs in registrations:
        result = await device.v1_properties.command.send(
            Cmd.SET_SCENES_SEGMENTS, {"data": [{"segs": segs}]}
        )
        if (
            not isinstance(result, list)
            or len(result) != 1
            or not isinstance(result[0], dict)
            or not result[0].get("tid")
            or result[0].get("map_flag") != floor
            or result[0].get("segs") != segs
        ):
            conflict(
                "The vacuum did not confirm the rooms on this floor. Refresh before retrying."
            )
        group.update({key: result[0][key] for key in ("tid", "map_flag", "segs")})
    await device.v1_properties.status.refresh()
    await device.v1_properties.rooms.refresh()
    current = {r.segment_id: r.iot_id for r in device.v1_properties.rooms.rooms or []}
    if device.v1_properties.status.current_map != floor or any(
        current.get(r.segment) != r.room_id for step in requested for r in step.rooms
    ):
        conflict("Rooms or floor changed during editing. Refresh before retrying.")
    for action, command in actions:
        action["param"] = packed(action.get("param"), command)
    return [a for a, _ in actions]


def comparable(param):
    result = copy.deepcopy(obj(param))
    for step in result["action"]["items"]:
        if isinstance(step, dict) and isinstance(step.get("param"), str):
            try:
                step["param"] = json.loads(step["param"])
            except ValueError:
                pass
    for trigger in result["triggers"]:
        if not isinstance(trigger, dict):
            continue
        trigger.pop("id", None)  # The cloud reassigns trigger IDs on writes.
        if trigger.get("type") == "TIMER":
            try:
                nested = obj(trigger["param"]).copy()
            except (TypeError, ValueError, KeyError):
                continue
            try:
                parsed = timer_view(trigger, 0)
                nested["cron"] = (parsed["time"], parsed["days"])
            except (KeyError, TypeError, ValueError):
                pass
            trigger["param"] = nested
    return result


async def save_workflow(service, ctrl, request, scene_id=None):
    device = ctrl.device
    api, user = service.account()
    home = await service.owned_home_id(device.duid)

    async def read():
        return await list_scene_details(api, user, device.duid)

    def preflight(scenes):
        if any(s["id"] != scene_id and s.get("name") == request.name for s in scenes):
            conflict("A routine already uses that name. Refresh the list.")
        if scene_id is None:
            return None
        scene = next((s for s in scenes if s["id"] == scene_id), None)
        if not scene or scene_revision(scene) != request.revision:
            conflict("This routine changed in Roborock. Reload it before editing.")
        return scene

    initial = await read()
    source = preflight(initial)
    if not source:
        if not request.steps or request.revision is not None:
            raise HTTPException(
                422, "Add at least one room-cleaning step to a new routine."
            )
        param = {
            "action": {"type": "S", "items": []},
            "matchType": "NONE",
            "triggers": [],
        }
    else:
        editable = view(source, device.duid)
        if (
            editable["steps"] is None
            and editable["timers"] is None
            or request.steps is not None
            and editable["steps"] is None
            or request.timers is not None
            and editable["timers"] is None
        ):
            conflict(
                "This workflow contains advanced mobile settings. Preserve them when editing."
            )
        param = copy.deepcopy(obj(source["param"]))
    if request.timers is not None:
        param["triggers"] = update_timers(request.timers, param["triggers"])
    if request.steps is not None:
        param["action"]["items"] = await update_steps(
            service, device, request.steps, param["action"]["items"], request.floor
        )
    expected = comparable(param)
    preflight(await read())
    if source:
        if comparable(source["param"]) != expected:
            await cloud_write(
                api, user, "PUT", f"/user/scene/{scene_id}/param", body=param
            )
    else:
        await cloud_write(
            api,
            user,
            "POST",
            "/v2/user/scene",
            body={
                "name": request.name,
                "type": "WORKFLOW",
                "enabled": request.enabled is not False,
                "homeId": home,
                "param": param,
            },
        )
    prior_ids = {s["id"] for s in initial}

    async def confirmed(name, enabled):
        for delay in (0, 0.4, 1):
            if delay:
                await asyncio.sleep(delay)
            matches = [
                s
                for s in await read()
                if (s["id"] == scene_id if source else s["id"] not in prior_ids)
                and s["name"] == name
            ]
            if (
                len(matches) == 1
                and matches[0].get("enabled", True) == enabled
                and comparable(matches[0]["param"]) == expected
            ):
                return matches[0]
        conflict(
            "Roborock has not confirmed the requested changes. Refresh before retrying."
        )

    original_enabled = (
        source.get("enabled", True) if source else request.enabled is not False
    )
    saved = await confirmed(
        source["name"] if source else request.name, original_enabled
    )
    if source and saved["name"] != request.name:
        await cloud_write(
            api,
            user,
            "PUT",
            f"/user/scene/{scene_id}/name",
            form={"name": request.name},
        )
        saved = await confirmed(request.name, original_enabled)
    if source and request.enabled is not None and request.enabled != original_enabled:
        await cloud_write(
            api,
            user,
            "PUT",
            f"/user/scene/{scene_id}/enable",
            form={"enabled": str(request.enabled).lower()},
        )
        saved = await confirmed(request.name, request.enabled)
    return view(saved, device.duid)


def register_workflows(app, service, controller):
    @app.get("/routines")
    async def workflow_page():
        return FileResponse(
            Path(__file__).resolve().parents[1] / "static" / "routines.html"
        )

    @app.get("/api/devices/{duid}/workflows")
    async def workflows(duid: str):
        ctrl = await controller(duid)
        api, user = service.account()
        async with asyncio.timeout(40):
            scenes = await list_scene_details(api, user, duid)
        try:
            async with asyncio.timeout(22):
                data = await inventory(service, ctrl.device)
        except (TimeoutError, OSError, RoborockException, ValueError):
            data = {"floor": None, "rooms": [], "modes": {}}
        return {
            **data,
            "timezone": getattr(ctrl.device.device_info, "time_zone_id", None),
            "routines": [view(s, duid) for s in scenes],
        }

    @app.post("/api/devices/{duid}/workflows", status_code=201)
    async def create(duid: str, request: Workflow):
        ctrl = await controller(duid)
        async with ctrl.write_lock, asyncio.timeout(90):
            return await save_workflow(service, ctrl, request)

    @app.put("/api/devices/{duid}/workflows/{scene_id}")
    async def update(duid: str, scene_id: int, request: Workflow):
        ctrl = await controller(duid)
        async with ctrl.write_lock, asyncio.timeout(90):
            return await save_workflow(service, ctrl, request, scene_id)
