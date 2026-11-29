import json
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from pydantic import ValidationError
from dusty.native import scene_revision
from dusty.workflows import Timer, Workflow, save_workflow, view


def sample():
    step = {
        "rooms": [{"segment": 2, "room_id": "12"}],
        "fan_power": 102,
        "water_box_mode": 200,
        "mop_mode": 300,
        "repeat": 1,
    }
    second = {
        **step,
        "rooms": [{"segment": 4, "room_id": "14"}],
        "fan_power": 105,
        "water_box_mode": 202,
        "repeat": 2,
    }
    return {
        "name": "Weekday floors",
        "floor": 0,
        "steps": [step, second],
        "timers": [
            {
                "time": "09:05",
                "days": [1, 3, 5],
                "timezone": "America/New_York",
                "enabled": True,
            }
        ],
    }


class WorkflowTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.scenes = []
        self.calls = []
        self.status = NS(
            refresh=AsyncMock(),
            current_map=0,
            fan_speed_mapping={102: "balanced", 105: "off"},
            water_mode_mapping={200: "off", 202: "medium"},
            mop_route_mapping={300: "standard"},
        )
        self.props = NS(
            status=self.status,
            rooms=NS(
                refresh=AsyncMock(),
                rooms=[
                    NS(segment_id=2, iot_id="12", name="Kitchen"),
                    NS(segment_id=4, iot_id="14", name="Hall"),
                ],
            ),
        )

        async def register(_cmd, body):
            return [
                {
                    **body["data"][0],
                    "map_flag": 0,
                    "tid": str(100 + self.props.command.send.await_count),
                }
            ]

        self.props.command = NS(send=AsyncMock(side_effect=register))
        self.ctrl = NS(device=NS(duid="vac", v1_properties=self.props))
        self.service = NS(
            account=lambda: (None, None),
            owned_home_id=AsyncMock(return_value=1),
            read_room_names=AsyncMock(return_value={}),
        )
        self.reader = AsyncMock(side_effect=lambda *a: deepcopy(self.scenes))
        self.enterContext(
            patch("dusty.workflows.list_scene_details", self.reader)
        )
        self.writer = AsyncMock(side_effect=self.vendor_write)
        self.enterContext(patch("dusty.workflows.cloud_write", self.writer))

    async def vendor_write(self, api, user, method, path, *, body=None, form=None):
        self.calls.append((method, path))
        if method == "POST":
            self.scenes.append({**deepcopy(body), "id": 15})
        elif path.endswith("/param"):
            self.scenes[0]["param"] = deepcopy(body)
        elif path.endswith("/name"):
            self.scenes[0]["name"] = form["name"]
        elif path.endswith("/enable"):
            self.scenes[0]["enabled"] = form["enabled"] == "true"
        for trigger in self.scenes[0]["param"]["triggers"]:
            trigger["id"] = len(self.calls) + 1000

    async def save(self, body, scene_id=None):
        return await save_workflow(self.service, self.ctrl, Workflow(**body), scene_id)

    async def test_create_from_empty_account_then_edit_timers_only(self):
        result = await self.save(sample())
        self.assertEqual(result["timers"][0]["days"], [1, 3, 5])
        self.assertEqual([s["fan_power"] for s in result["steps"]], [102, 105])
        self.assertEqual([s["rooms"] for s in result["steps"]], [[2], [4]])
        actions = deepcopy(self.scenes[0]["param"]["action"])
        timer = {
            **result["timers"][0],
            "time": "18:15",
            "enabled": False,
            "days": [0, 6],
        }
        self.props.command.send.reset_mock()
        changed = await self.save(
            {"name": "Weekend", "revision": result["revision"], "timers": [timer]}, 15
        )
        self.assertEqual(changed["name"], "Weekend")
        self.assertEqual(changed["timers"][0], timer)
        self.assertEqual(self.scenes[0]["param"]["action"], actions)
        self.props.command.send.assert_not_awaited()
        self.assertEqual(
            self.calls,
            [
                ("POST", "/v2/user/scene"),
                ("PUT", "/user/scene/15/param"),
                ("PUT", "/user/scene/15/name"),
            ],
        )

    async def test_edit_reorder_and_preserve_vendor_metadata(self):
        await self.save(sample())
        scene = self.scenes[0]
        steps = scene["param"]["action"]["items"]
        inner = json.loads(steps[0]["param"])
        inner["params"]["data"][0]["auto_dry"] = 1
        steps[0]["param"] = json.dumps(inner)
        request = sample()
        a, b = request["steps"]
        request.update(
            revision=scene_revision(scene),
            steps=[{**b, "original": 1}, {**a, "original": 0, "repeat": 2}],
        )
        request.pop("timers")
        self.props.command.send.reset_mock()
        saved = await self.save(request, 15)
        self.assertEqual([s["rooms"] for s in saved["steps"]], [[4], [2]])
        moved = self.scenes[0]["param"]["action"]["items"][1]
        self.assertEqual(moved["id"], 2)
        self.assertEqual(json.loads(moved["param"])["params"]["data"][0]["auto_dry"], 1)
        self.props.command.send.assert_not_awaited()

    async def test_schedule_existing_zone_routine_preserves_mobile_actions(self):
        await self.save(sample())
        scene = self.scenes[0]
        step = scene["param"]["action"]["items"][0]
        step["param"] = json.dumps(
            {
                "id": 1,
                "method": "do_scenes_zones",
                "params": {"data": [{"tid": "native"}]},
            }
        )
        before = deepcopy(scene["param"]["action"])
        saved = await self.save(
            {"name": scene["name"], "revision": scene_revision(scene), "timers": []}, 15
        )
        self.assertEqual(before, scene["param"]["action"])
        self.assertIsNone(saved["steps"])
        self.assertEqual(saved["timers"], [])

    async def test_invalid_floor_or_unsupported_setting_never_registers(self):
        for edits in ("floor", "mode", "removed-room"):
            body = sample()
            if edits == "floor":
                body["floor"] = 5
            if edits == "mode":
                body["steps"][-1]["mop_mode"] = 999
            if edits == "removed-room":
                body["steps"][-1]["rooms"][0]["room_id"] = "different"
            with self.assertRaises(HTTPException):
                await self.save(body)
        self.props.command.send.assert_not_awaited()
        self.writer.assert_not_awaited()

    async def test_concurrent_phone_change_blocks_cloud_write(self):
        saved = await self.save(sample())
        scene = deepcopy(self.scenes[0])
        self.reader.side_effect = [[scene], [{**scene, "name": "Changed on phone"}]]
        self.writer.reset_mock()
        with self.assertRaises(HTTPException) as err:
            await self.save(
                {"name": saved["name"], "revision": saved["revision"], "timers": []}, 15
            )
        self.assertEqual(err.exception.status_code, 409)
        self.writer.assert_not_awaited()

    async def test_missing_cloud_changes_never_report_success(self):
        self.writer.side_effect = None
        with (
            patch("dusty.workflows.asyncio.sleep", AsyncMock()),
            self.assertRaises(HTTPException),
        ):
            await self.save(sample())
        self.writer.assert_awaited_once()

    async def test_duplicate_submit_does_not_create_a_second_scene(self):
        await self.save(sample())
        with self.assertRaises(HTTPException):
            await self.save(sample())
        self.assertEqual(len(self.scenes), 1)

    async def test_global_enable_and_trigger_enable_are_independent(self):
        saved = await self.save({**sample(), "enabled": False})
        self.assertFalse(saved["enabled"])
        changed = await self.save(
            {"name": saved["name"], "revision": saved["revision"], "enabled": True}, 15
        )
        self.assertTrue(changed["enabled"])
        self.assertEqual(changed["timers"], saved["timers"])

    async def test_complex_trigger_is_preserved_or_rejected(self):
        await self.save(sample())
        scene = self.scenes[0]
        scene["param"]["triggers"] = [{"type": "SENSOR", "param": "motion"}]
        self.assertIsNone(view(scene, "vac")["timers"])
        with self.assertRaises(HTTPException):
            await self.save(
                {
                    "name": scene["name"],
                    "revision": scene_revision(scene),
                    "timers": [],
                },
                15,
            )
        self.assertEqual(
            scene["param"]["triggers"], [{"type": "SENSOR", "param": "motion"}]
        )

    def test_invalid_times_and_timezones(self):
        for values in (
            {"time": "24:00"},
            {"days": []},
            {"days": [3, 3]},
            {"timezone": "No/Such_Zone"},
        ):
            with self.assertRaises(ValidationError):
                Timer(**{**sample()["timers"][0], **values})
