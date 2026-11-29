"""Narrow mobile operations missing from the pinned SDK. All writes target Roborock."""

import asyncio
import copy
import hashlib
import json

from fastapi import HTTPException
from roborock.roborock_typing import RoborockCommand as Cmd
from roborock.web_api._hawk import _compact_json


async def cloud_write(api, user, method, path, *, form=None, body=None):
    if form is not None:
        req = api._rriot_request(user, path, formdata=form)
        result = await req.request(method, path, data=form)
    else:
        req = api._rriot_request(user, path, body=body, extra_headers={"Content-Type": "application/json"})
        result = await req.request(method, path, data=_compact_json(body).encode())
    if not isinstance(result, dict) or result.get("success") is not True:
        raise HTTPException(502, "Roborock did not confirm this write. Refresh before retrying.")


def tagged_rooms(table):
    """Only replace a table whose complete shape and tags can be preserved."""
    if not isinstance(table, list) or not table:
        raise HTTPException(409, "This firmware did not return an editable room table.")
    rows = {}
    for row in table:
        if (not isinstance(row, list) or len(row) != 3 or type(row[0]) is not int
                or type(row[2]) is not int or not isinstance(row[1], (str, int)) or row[0] in rows):
            raise HTTPException(409, "Unrecognized room table. Use the mobile app for this edit.")
        rows[row[0]] = (str(row[1]), row[2])
    return rows


async def rename_room(service, ctrl, segment, previous_id, expected_floor, name):
    api, user = service.account()
    p = ctrl.device.v1_properties
    await p.status.refresh()
    ctrl._require_editable()
    if p.status.current_map != expected_floor or expected_floor is None:
        raise HTTPException(409, "The active floor changed or could not be identified.")
    rows = tagged_rooms(await p.command.send(Cmd.GET_ROOM_MAPPING))
    if segment not in rows or rows[segment][0] != previous_id:
        raise HTTPException(409, "The selected room changed. Refresh and select it again.")
    home_id = await service.owned_home_id(ctrl.device.duid)
    async def find_room():
        matches = [r for r in await api.get_rooms(user, home_id) if r.name == name]
        if len(matches) > 1:
            raise HTTPException(409, "Several Roborock rooms share that name. Choose a unique name.")
        return matches[0].iot_id if matches else None

    target = await find_room()
    if target is None:
        await cloud_write(api, user, "POST", f"/user/homes/{home_id}/rooms", form={"name": name})
        target = await find_room()
    if target is None:
        raise HTTPException(409, "Room creation is unconfirmed. Refresh the mobile app before retrying.")
    if target == previous_id:
        return
    if any(rid == target for rid, tag in rows.values()):
        raise HTTPException(409, "Another segment on this floor already uses this Roborock room.")
    await p.status.refresh()
    ctrl._require_editable()
    if p.status.current_map != expected_floor or tagged_rooms(await p.command.send(Cmd.GET_ROOM_MAPPING)) != rows:
        raise HTTPException(409, "The room mapping changed. Refresh before assigning the name.")
    edit = [{"robotRoomId": sid, "iotRoomId": target if sid == segment else rid, "robotTagId": tag}
            for sid, (rid, tag) in sorted(rows.items())]
    await p.command.send(Cmd.NAME_SEGMENT, {"data": edit, "need_retry": 1})
    ctrl._after_room_edit()
    expected = {**rows, segment: (target, rows[segment][1])}
    for delay in (0, .6, 1.2):
        await asyncio.sleep(delay)
        await p.status.refresh()
        if p.status.current_map != expected_floor:
            break
        saved = tagged_rooms(await p.command.send(Cmd.GET_ROOM_MAPPING))
        if saved == expected and await find_room() == target:
            return
    raise HTTPException(409, "Roborock has not confirmed the new room mapping. Check the mobile app.")


async def list_scene_details(api, user, duid):
    path = f"/user/scene/device/{duid}"
    result = await api._rriot_request(user, path).request("GET", path)
    if not result.get("success") or not isinstance(result.get("result"), list):
        raise HTTPException(502, "Could not read native routine details.")
    return result["result"]


def room_template(scene, duid):
    """Preserve an existing device's known cleaning profile and manual workflow format."""
    try:
        param = scene["param"]
        if isinstance(param, str):
            param = json.loads(param)
        steps = param["action"]["items"]
        if (scene.get("type") != "WORKFLOW" or param["action"]["type"] != "S"
                or param.get("triggers") != [] or param.get("matchType") != "NONE" or len(steps) != 1):
            return None
        step = steps[0]
        command = json.loads(step["param"])
        groups = command["params"]["data"]
        if (step["type"] != "CMD" or step["entityId"] != duid or command["method"] != "do_scenes_segments"
                or not isinstance(groups, list) or len(groups) != 1 or not isinstance(groups[0], dict)
                or groups[0].get("new_segments") or groups[0].get("new_zones")
                or groups[0].get("region_num", 0) or not groups[0].get("segs")):
            return None
        if any(not isinstance(s, dict) or s.keys() != {"sid"} or type(s["sid"]) is not int
               for s in groups[0]["segs"]):
            return None
        return copy.deepcopy(param), command
    except (TypeError, KeyError, IndexError, ValueError):
        return None


def scene_revision(scene):
    data = [scene.get(k) for k in ("id", "name", "param", "enabled")]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


async def save_room_routine(service, ctrl, source_id, selected, expected_floor, name, revision, editing=False):
    device = ctrl.device
    api, user = service.account()
    home_id = await service.owned_home_id(device.duid)
    p = device.v1_properties
    scenes = await list_scene_details(api, user, device.duid)
    if not editing and any(scene.get("name") == name for scene in scenes):
        raise HTTPException(409, "A native routine with that name already exists. Refresh the list.")
    source = next((s for s in scenes if s["id"] == source_id), None)
    if source is None or scene_revision(source) != revision:
        raise HTTPException(409, "The routine changed. Refresh before saving.")
    template = room_template(source, device.duid)
    if not template:
        raise HTTPException(409, "The source routine changed. Choose a single-step manual room routine.")
    await p.status.refresh()
    await p.rooms.refresh()
    room_ids = {r.segment_id: r.iot_id for r in p.rooms.rooms or []}
    if expected_floor is None or p.status.current_map != expected_floor or any(room_ids.get(s) != rid for s, rid in selected):
        raise HTTPException(409, "The selected floor or rooms changed. Refresh and select them again.")
    param, command = template
    group = command["params"]["data"][0]
    segments = [{"sid": sid} for sid, rid in selected]
    ref = await p.command.send(Cmd.SET_SCENES_SEGMENTS, {"data": [{"segs": segments}]})
    if not isinstance(ref, list) or len(ref) != 1 or not isinstance(ref[0], dict):
        raise HTTPException(409, "The vacuum did not return a native room selection.")
    registered = ref[0]
    if (not registered.get("tid") or registered.get("map_flag") != expected_floor
            or [s.get("sid") for s in registered.get("segs", [])] != [s["sid"] for s in segments]):
        raise HTTPException(409, "The vacuum did not confirm the requested rooms and floor.")
    group.update({key: registered[key] for key in ("tid", "map_flag", "segs")})
    param["action"]["items"][0]["param"] = _compact_json(command)
    if editing:
        current = next((s for s in await list_scene_details(api, user, device.duid) if s["id"] == source_id), None)
        if current is None or scene_revision(current) != revision:
            raise HTTPException(409, "The routine changed in Roborock while you were editing.")
        await cloud_write(api, user, "PUT", f"/user/scene/{source_id}/param", body=param)
    else:
        param["action"]["items"][0]["name"] = name
        body = {"enabled": True, "homeId": home_id, "name": name, "type": "WORKFLOW", "param": param}
        await cloud_write(api, user, "POST", "/v2/user/scene", body=body)
    saved = await list_scene_details(api, user, device.duid)
    for scene in saved:
        matches = scene["id"] == source_id if editing else scene["name"] == name
        if matches and (clean := room_template(scene, device.duid)):
            read_group = clean[1]["params"]["data"][0]
            if (str(read_group.get("tid")) == str(registered["tid"])
                    and read_group.get("map_flag") == expected_floor and read_group.get("segs") == registered["segs"]):
                return {"id": scene["id"], "name": scene["name"]}
    raise HTTPException(409, "Save sent. Roborock has not confirmed the new routine. Refresh before retrying.")
