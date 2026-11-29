import asyncio
import base64
from contextlib import closing
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI, HTTPException
from roborock.data.containers import HomeDataSchedule
from roborock.data.camera import CameraQuality, CameraSdpDescription, CameraTurnServer
from roborock.exceptions import RoborockUnsupportedFeature
from roborock.roborock_typing import RoborockCommand as Cmd

from dusty.hardware import register_hardware, ScheduleChange, schedule_view, store_report
from dusty.native import tagged_rooms, rename_room, save_room_routine, room_template, scene_revision


def make_scene(duid="vac", scheduled=False):
    command = {"id": 1, "method": "do_scenes_segments", "params": {
        "data": [{"tid": "original", "map_flag": 0, "segs": [{"sid": 2}], "fan_power": 104}], "source": 101}}
    step = {"id": 1, "type": "CMD", "entityId": duid, "param": json.dumps(command)}
    settings = {"action": {"type": "S", "items": [step]}, "matchType": "NONE",
                "triggers": [1] if scheduled else [], "tagId": "existing"}
    return {"id": 1, "name": "Dinner", "type": "WORKFLOW", "param": json.dumps(settings)}


class NativeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.camera = AsyncMock()
        self.camera.rpc_channel.send_command.return_value = {"dev_ice": []}
        self.props = NS(camera=self.camera, map_content=AsyncMock(), command=AsyncMock(), rooms=AsyncMock(),
                        status=NS(current_map=0, refresh=AsyncMock()))
        self.props.rooms.rooms = [NS(segment_id=2, iot_id="30")]
        self.ctrl = NS(device=NS(v1_properties=self.props, duid="vac"), write_lock=asyncio.Lock(),
                       _require_editable=MagicMock(), _after_room_edit=MagicMock())
        self.cloud = AsyncMock()
        self.service = NS(account=lambda: (self.cloud, "user"), owned_home_id=AsyncMock(return_value=42),
                          _controllers={"vac": self.ctrl})
        app = FastAPI()
        register_hardware(app, self.service, AsyncMock(return_value=self.ctrl), lambda ws: True)
        self.routes = {route.name: route.endpoint for route in app.routes}

    def test_template_filters_triggers_and_foreign_devices(self):
        self.assertIsNotNone(room_template(make_scene(), "vac"))
        self.assertIsNone(room_template(make_scene(scheduled=True), "vac"))
        self.assertIsNone(room_template(make_scene("other"), "vac"))

    def test_unrecognized_room_table_is_read_only(self):
        for table in ([], [[1, "a"]], [[1, "a", 2, 3]], [[1, "a", 2], [1, "b", 2]]):
            with self.assertRaises(HTTPException):
                tagged_rooms(table)

    def test_room_specific_settings_cannot_be_discarded(self):
        scene = make_scene()
        param = json.loads(scene["param"])
        step = param["action"]["items"][0]
        cmd = json.loads(step["param"])
        cmd["params"]["data"][0]["segs"] = [{"sid": 2, "repeat": 3}]
        step["param"] = json.dumps(cmd)
        scene["param"] = param
        self.assertIsNone(room_template(scene, "vac"))

    async def test_rename_rejects_readback_on_a_different_segment(self):
        old = [[2, "30", 3], [4, "41", 8]]
        wrong = [[2, "30", 3], [4, "73", 8]]
        self.props.command.send.side_effect = [old, old, ["ok"], wrong, wrong, wrong]
        self.cloud.get_rooms.return_value = [NS(name="Kitchen", iot_id="73")]
        with patch("dusty.native.asyncio.sleep", AsyncMock()), self.assertRaises(HTTPException) as error:
            await rename_room(self.service, self.ctrl, 2, "30", 0, "Kitchen")
        self.assertEqual(error.exception.status_code, 409)

    async def test_rename_preserves_other_native_rooms_and_tags(self):
        old = [[2, "30", 3], [4, "41", 8]]
        self.props.command.send.side_effect = [old, old, ["ok"], [[2, "73", 3], [4, "41", 8]]]
        self.cloud.get_rooms.return_value = [NS(name="Kitchen", iot_id="73")]
        await rename_room(self.service, self.ctrl, 2, "30", 0, "Kitchen")
        command, body = self.props.command.send.await_args_list[2].args
        self.assertEqual(command, Cmd.NAME_SEGMENT)
        self.assertEqual(body["data"][1], {"robotRoomId": 4, "iotRoomId": "41", "robotTagId": 8})
        self.assertEqual(body["data"][0]["iotRoomId"], "73")

    async def test_stale_schedule_does_not_write(self):
        job = HomeDataSchedule(id=1, cron="0 8 * * *", repeated=True, enabled=True, param={"mode": 4})
        self.cloud.get_schedules.return_value = [job]
        with self.assertRaises(HTTPException) as err:
            await self.routes["change_schedule"]("vac", 1, ScheduleChange(revision="outdated", enabled=False))
        self.assertEqual(err.exception.status_code, 409)
        self.cloud.update_job.assert_not_awaited()

    async def test_schedule_toggle_preserves_settings_and_reads_back(self):
        from dataclasses import replace
        job = HomeDataSchedule(id=1, cron="0 8 * * *", repeated=True, enabled=True, param={"mode": 4})
        saved = replace(job, enabled=False)
        self.cloud.get_schedules.side_effect = [[job], [saved]]
        result = await self.routes["change_schedule"]("vac", 1, ScheduleChange(revision=schedule_view(job)["revision"], enabled=False))
        self.cloud.update_job.assert_awaited_once_with("user", "vac", saved)
        self.assertFalse(result["enabled"])

    async def test_edit_existing_device_job_time_and_days_preserves_command(self):
        from dataclasses import replace
        job = HomeDataSchedule(id=1, cron="0 8 * * *", repeated=True, enabled=True,
                               param={"method":"server_scheduled_start","params":[{"segments":"2,4"}]})
        saved = replace(job, cron="5 19 * * 1,3")
        self.cloud.get_schedules.side_effect = [[job], [saved]]
        result = await self.routes["change_schedule"]("vac", 1, ScheduleChange(
            revision=schedule_view(job)["revision"], enabled=True, time="19:05", days=[3,1]))
        self.cloud.update_job.assert_awaited_once_with("user", "vac", saved)
        self.assertEqual(result["weekly"], {"time":"19:05","days":[1,3]})

    async def test_native_routine_round_trip(self):
        original = make_scene()
        saved = {"id": 12, "name": "Morning"}
        async def save(api, user, method, path, *, body):
            self.assertEqual((method, path), ("POST", "/v2/user/scene"))
            self.assertEqual(body["homeId"], 42)
            self.assertEqual(body["param"]["triggers"], [])
            saved.update(body)
        self.props.command.send.return_value = [{"tid": "fresh", "map_flag": 0, "segs": [{"sid": 2}]}]
        with patch("dusty.native.list_scene_details", AsyncMock(side_effect=[[original], [saved]])), patch("dusty.native.cloud_write", save):
            result = await save_room_routine(self.service, self.ctrl, 1, [(2, "30")], 0, "Morning", scene_revision(original))
        self.assertEqual(result, {"id": 12, "name": "Morning"})
        self.assertIn("original", original["param"])

    async def test_native_edit_conflict_between_device_and_cloud(self):
        original = make_scene()
        self.props.command.send.return_value = [{"tid": "fresh", "map_flag": 0, "segs": [{"sid": 2}]}]
        changed = {**original, "name":"Renamed on phone"}
        with patch("dusty.native.list_scene_details", AsyncMock(side_effect=[[original], [changed]])), patch("dusty.native.cloud_write", AsyncMock()) as write:
            with self.assertRaises(HTTPException):
                await save_room_routine(self.service, self.ctrl, 1, [(2, "30")], 0, "Dinner", scene_revision(original), True)
            write.assert_not_awaited()

    async def test_failed_map_refresh_cannot_return_cached_image(self):
        self.props.map_content.image_content = b"\x89PNG\r\n\x1a\nold"
        self.props.map_content.refresh.side_effect = TimeoutError()
        result = await self.routes["fresh_map"]("vac")
        self.assertFalse(result["ok"])
        self.assertNotIn("value", result)

    def socket(self, messages):
        ws = AsyncMock()
        ws.scope = {"scheme": "ws"}
        ws.headers = {"origin": "http://localhost:8765", "host": "localhost:8765"}
        ws.receive_json.side_effect = messages
        return ws

    async def test_camera_session_exchanges_offer_and_releases_preview(self):
        ws = self.socket([])
        answered = asyncio.Event()
        requests = iter([{"pin":"1234"}, {"sdp":"offer"}])
        async def read():
            item = next(requests, None)
            if item is not None:
                return item
            await answered.wait()
            return {"type": "stop"}
        async def sent(data):
            if "answer" in data:
                answered.set()
        ws.receive_json.side_effect = read
        ws.send_json.side_effect = sent
        self.camera.get_turn_server.return_value = CameraTurnServer(urls=["turn:example.invalid"])
        self.camera.get_sdp_answer.return_value = CameraSdpDescription(sdp="answer", type="answer")
        await self.routes["preview"](ws, "vac")
        self.camera.send_sdp_offer.assert_awaited_once_with("offer")
        self.camera.stop_preview.assert_awaited_once()
        self.assertEqual(ws.send_json.await_args_list[-1].args[0], {"stopped":True})

    async def test_stop_during_robot_sdp_poll_releases_camera(self):
        self.camera.get_turn_server.return_value = CameraTurnServer(urls=["turn:example.invalid"])
        self.camera.get_sdp_answer.return_value = None
        ws = self.socket([{"pin":"1234"}, {"sdp":"offer"}, {"type":"stop"}])
        await asyncio.wait_for(self.routes["preview"](ws, "vac"), 1)
        self.camera.stop_preview.assert_awaited_once()
        self.assertEqual(ws.send_json.await_args_list[-1].args[0], {"stopped":True})

    async def test_full_hd_start_and_live_quality_responses(self):
        self.camera.get_turn_server.return_value = CameraTurnServer(urls=["turn:example.invalid"])
        self.camera.set_quality.side_effect = [RoborockUnsupportedFeature(), TimeoutError(), None]
        ws = self.socket([{"pin":"1234", "quality":"FHD"}, {"sdp":"offer"}, {"type":"heartbeat", "connected":True},
                          *[{"type":"control", "id":i, "action":"quality", "value":q}
                            for i, q in enumerate(["SD", "HD", "FHD"], start=1)], {"type":"stop"}])
        answer = CameraSdpDescription(sdp="answer", type="answer")
        with patch("dusty.hardware.preview_answer", AsyncMock(return_value=answer)):
            await self.routes["preview"](ws, "vac")
        self.assertEqual(self.camera.start_preview.await_args.args[-1], CameraQuality.FHD)
        events = [call.args[0] for call in ws.send_json.await_args_list if "ack" in call.args[0]]
        self.assertIn("switching is unavailable", events[0]["controlError"])
        self.assertIn("in time", events[1]["controlError"])
        self.assertEqual(events[2], {"ack":3})
        self.camera.set_quality.assert_awaited_with(CameraQuality.FHD)
        self.camera.stop_preview.assert_awaited_once()

    async def test_full_hd_open_failure_offers_hd_without_another_unlock_attempt(self):
        self.camera.start_preview.side_effect = ValueError("rejected")
        ws = self.socket([{"pin":"1234", "quality":"FHD"}])
        await self.routes["preview"](ws, "vac")
        errors = [call.args[0]["error"] for call in ws.send_json.await_args_list if "error" in call.args[0]]
        self.assertEqual(len(errors), 1)
        self.assertIn("Select HD and unlock again", errors[0])
        self.camera.check_password.assert_awaited_once()
        self.camera.start_preview.assert_awaited_once()
        self.camera.stop_preview.assert_not_awaited()

    async def test_camera_rejected_pin_does_not_stop_another_viewer(self):
        self.camera.check_password.side_effect = ValueError("refused")
        await self.routes["preview"](self.socket([{"pin":"1234"}]), "vac")
        self.camera.start_preview.assert_not_awaited()
        self.camera.stop_preview.assert_not_awaited()

    async def test_camera_can_require_ice_before_answer(self):
        from dusty.hardware import preview_answer
        gate = asyncio.Event()
        keep_open = asyncio.Event()
        async def answer():
            return CameraSdpDescription(sdp="answer", type="answer") if gate.is_set() else None
        async def receive():
            if gate.is_set():
                await keep_open.wait()
            return {"candidate": {"candidate":"candidate:1 1 udp 123 127.0.0.1 5000 typ host", "sdpMid":"0", "sdpMLineIndex":0}}
        self.camera.get_sdp_answer.side_effect = answer
        self.camera.rpc_channel.send_command.return_value = {"dev_ice":"retry"}
        self.camera.send_ice_candidate.side_effect = lambda candidate: gate.set()
        ws = self.socket([])
        ws.receive_json.side_effect = receive
        result = await asyncio.wait_for(preview_answer(ws, self.camera, set()), 2)
        self.assertEqual(result.sdp, "answer")
        self.camera.send_ice_candidate.assert_awaited_once()

    async def test_camera_waits_for_candidates_and_keeps_usable_entries(self):
        from dusty.hardware import remote_candidates
        ws, seen = self.socket([]), set()
        valid = {"candidate":"candidate:1 1 udp 123 127.0.0.1 5000 typ host","sdpMid":"0","sdpMLineIndex":0}
        encoded = base64.b64encode(json.dumps(valid).encode()).decode()
        self.camera.rpc_channel.send_command.side_effect = [
            {"dev_ice":"retry"}, [{"dev_ice":"retry"}], "retry", ["retry"], {"dev_ice":[]},
            {"dev_ice":["broken", encoded]}, [{"dev_ice":[encoded]}]]
        for _ in range(7):
            await remote_candidates(ws, self.camera, seen)
        self.camera.rpc_channel.send_command.assert_awaited_with(Cmd.GET_DEVICE_ICE)
        ws.send_json.assert_awaited_once_with({"candidate":valid})

    async def test_unreadable_video_reply_reports_accepted_unlock_and_releases_camera(self):
        from roborock.exceptions import RoborockParsingException
        self.camera.get_turn_server.return_value = CameraTurnServer(urls=["turn:example.invalid"])
        self.camera.get_sdp_answer.side_effect = RoborockParsingException("test","sdp",{}, "private test detail")
        ws = self.socket([])
        initial = iter([{"pin":"0000"}, {"sdp":"offer"}])
        async def read():
            msg = next(initial, None)
            if msg is None:
                await asyncio.Event().wait()
            return msg
        ws.receive_json.side_effect = read
        await asyncio.wait_for(self.routes["preview"](ws, "vac"), 2)
        errors = [item.args[0]["error"] for item in ws.send_json.await_args_list if "error" in item.args[0]]
        self.assertEqual(len(errors), 1)
        self.assertIn("Unlock accepted", errors[0])
        self.assertIn("unreadable video answer", errors[0])
        self.assertNotIn("private test detail", errors[0])
        self.camera.check_password.assert_awaited_once()
        self.camera.stop_preview.assert_awaited_once()

    async def test_invalid_candidate_envelope_fails_clearly(self):
        from dusty.hardware import CameraSignalError, remote_candidates, send_local_candidate
        self.camera.rpc_channel.send_command.return_value = {"wrong_key":[]}
        with self.assertRaisesRegex(CameraSignalError, "unreadable network"):
            await remote_candidates(self.socket([]), self.camera, set())
        await send_local_candidate(self.camera, {"candidate":""})
        self.camera.send_ice_candidate.assert_not_awaited()

    async def test_sdk_handshake_survives_pending_sdp_and_ice(self):
        from roborock.devices.traits.v1.camera import CameraTrait
        from dusty.hardware import preview_answer
        camera = CameraTrait()
        camera._rpc_channel = AsyncMock()
        sdp = "v=0\r\ns=fixture\r\n"
        encoded = base64.b64encode(json.dumps({"type":"answer","sdp":sdp}).encode()).decode()
        replies = iter([(Cmd.GET_DEVICE_SDP, {"dev_sdp":"retry"}), (Cmd.GET_DEVICE_ICE, [{"dev_ice":"retry"}]),
                        (Cmd.GET_DEVICE_SDP, {"dev_sdp":encoded})])
        async def rpc(command):
            expected, reply = next(replies)
            self.assertEqual(command, expected)
            return reply
        camera._rpc_channel.send_command.side_effect = rpc
        ws = self.socket([])
        ws.receive_json.side_effect = asyncio.Event().wait
        result = await asyncio.wait_for(preview_answer(ws, camera, set()), 3)
        self.assertEqual(result.sdp, sdp)
        self.assertEqual(camera._rpc_channel.send_command.await_count, 3)

    async def test_camera_controls_need_an_owned_steering_session(self):
        from dusty.camera_controls import ViewerControls
        controls = ViewerControls(self.ctrl)
        self.props.command.send.return_value = ["ok"]
        with self.assertRaises(ValueError):
            await controls.apply("move", "forward")
        self.props.status.state = NS(name="charging")
        await controls.apply("steering", True)
        self.props.status.state = NS(name="remote_control_active")
        await controls.apply("move", "left")
        cmd, body = self.props.command.send.await_args.args
        self.assertEqual(cmd, Cmd.APP_RC_MOVE)
        self.assertEqual(body[0], {"velocity":0, "omega":1.05, "duration":350, "seqnum":1})
        await controls.apply("voice", True)
        await controls.apply("quality", "SD")
        await controls.close()
        self.props.command.send.assert_awaited_with(Cmd.APP_RC_END, None)
        self.camera.stop_voice_chat.assert_awaited_once()

    async def test_lan_camera_accepts_its_https_origin(self):
        ws = self.socket([{"type":"stop"}])
        ws.scope = {"scheme":"wss"}
        ws.headers = {"host":"192.168.1.20:8766","origin":"https://192.168.1.20:8766"}
        await self.routes["preview"](ws, "vac")
        ws.accept.assert_awaited_once()
        self.camera.start_preview.assert_not_awaited()

    async def test_lan_camera_requires_matching_origin_scheme(self):
        ws = self.socket([])
        ws.scope = {"scheme":"wss"}
        await self.routes["preview"](ws, "vac")
        ws.accept.assert_not_awaited()
        ws.close.assert_awaited_once_with(code=1008)

    async def test_camera_failure_after_start_releases_preview(self):
        self.camera.get_turn_server.side_effect = TimeoutError()
        await self.routes["preview"](self.socket([{"pin":"1234"}]), "vac")
        self.camera.stop_preview.assert_awaited_once()

    def test_report_storage(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            store_report({"model": "synthetic", "map_pass": False}, Path(tmp))
            with closing(sqlite3.connect(Path(tmp) / "reports.sqlite3")) as db:
                row = db.execute("SELECT payload FROM reports").fetchone()
            self.assertFalse(json.loads(row[0])["map_pass"])
