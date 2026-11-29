import asyncio
import io
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from PIL import Image
from roborock.roborock_typing import RoborockCommand as Cmd

from maprender import RenderedMap
from dusty.camera_controls import CruiseError, ViewerControls


class CruiseTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        buf = io.BytesIO()
        image = Image.new("RGBA", (6, 6), (7, 0, 0, 255))
        for col, color in enumerate([(0, 0, 0, 0), (0, 1, 0, 255), (0, 2, 0, 255), (0, 3, 0, 255)]):
            image.putpixel((col, 0), color)
        image.save(buf, format="PNG")
        self.floor = RenderedMap("map", 24, 24, b"", buf.getvalue(), {}, None, None,
                                 top=200, left=100, img_height=6)
        self.target = {"x": 12, "y": 12, "revision": "current"}
        self.status = NS(state=NS(name="charging"), refresh=AsyncMock(), error_code=0, in_cleaning=0)
        self.send = AsyncMock(return_value=["ok"])
        props = NS(status=self.status, command=NS(send=self.send))
        self.ctrl = NS(write_lock=asyncio.Lock(), device=NS(v1_properties=props),
                       check_edit_revision=AsyncMock(), _require_map=lambda: self.floor)
        self.viewer = ViewerControls(self.ctrl)

    async def test_destination_status_and_stop_belong_to_viewer(self):
        await self.viewer.apply("cruise", self.target)
        self.ctrl.check_edit_revision.assert_awaited_once_with("current")
        self.send.assert_awaited_once_with(Cmd.APP_GOTO_TARGET, [5150, 10100])
        self.assertEqual(await self.viewer.apply("cruise-status", None), "pending")
        self.status.state.name = "going_to_target"
        self.assertEqual(await self.viewer.apply("cruise-status", None), "moving")
        await ViewerControls(self.ctrl).close()
        self.assertEqual(self.send.await_count, 1)
        await self.viewer.close()
        self.send.assert_awaited_with(Cmd.STOP_GOTO_TARGET, None)
        await self.viewer.apply("stop-cruise", None)
        self.assertEqual(self.send.await_count, 2)

    async def test_ended_trip_leaves_subsequent_motion_alone(self):
        await self.viewer.apply("cruise", self.target)
        self.status.state.name = "going_to_target"
        await self.viewer.apply("cruise-status", None)
        self.status.state.name = "idle"
        self.assertEqual(await self.viewer.apply("cruise-status", None), "ended")
        await self.viewer.close()
        self.assertEqual(self.send.await_count, 1)

    async def test_old_floor_and_busy_vacuum_refuse_trip(self):
        self.ctrl.check_edit_revision.side_effect = ValueError("changed")
        with self.assertRaisesRegex(CruiseError, "map changed"):
            await self.viewer.apply("cruise", self.target)
        self.ctrl.check_edit_revision.side_effect = None
        for field, value in [("in_cleaning", 1), ("error_code", 2), ("state", NS(name="cleaning"))]:
            with self.subTest(field=field):
                original = getattr(self.status, field)
                setattr(self.status, field, value)
                with self.assertRaisesRegex(CruiseError, "idle"):
                    await self.viewer.apply("cruise", self.target)
                setattr(self.status, field, original)
        self.send.assert_not_awaited()

    def test_mask_bounds_and_forbidden_targets(self):
        for x in (False, "12", -1, 0, 4, 8, 24, float("nan")):
            with self.subTest(x=x), self.assertRaises(ValueError):
                self.floor.cruise_target(x, 0)
        self.assertEqual(self.floor.cruise_target(12, 0), (5150, 10250))
        self.floor.restrictions = [{"type":"no_go", "mm":[5100,10050,5200,10050,5200,10150,5100,10150]}]
        with self.assertRaisesRegex(ValueError, "no-go"):
            self.floor.cruise_target(12, 12)
        self.floor.restrictions = [{"type":"wall", "mm":[5100,10100,5200,10100]}]
        with self.assertRaisesRegex(ValueError, "wall"):
            self.floor.cruise_target(12, 12)
