from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, MagicMock

from roborock.exceptions import RoborockException

from robot import DeviceController


class FloorCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.rpc = AsyncMock()
        props = NS(status=NS(current_map=1, state=None), rooms=NS(refresh=AsyncMock(), rooms=[]),
                   maps=NS(refresh=AsyncMock(), map_info=[]), map_content=NS(rpc_channel=self.rpc))
        self.ctrl = DeviceController(NS(duid="fixture", v1_properties=props), room_reader=AsyncMock(return_value={}))
        self.rendered = MagicMock()
        self.rendered.as_payload.side_effect = lambda *a, **kw: {}
        self.rendered.rooms = []
        self.rendered.left = self.rendered.top = self.rendered.img_height = 0
        self.rendered.image_version = self.rendered.version = "map"
        self.rendered.restrictions = self.rendered.no_carpet_zones = []
        self.ctrl._renderer.render = MagicMock(return_value=self.rendered)
        self.rpc.send_command.return_value = b"floorplan"

    async def test_new_floor_reuses_segment_ids_without_old_labels(self):
        first = await self.ctrl.map()
        self.ctrl._room_names = {1: "Downstairs kitchen"}
        self.ctrl._p.status.current_map = 2
        self.ctrl._p.rooms.refresh.side_effect = RoborockException("offline")
        result = await self.ctrl.map(since=first["version"])
        self.assertEqual(result["current_map"], 2)
        self.assertNotEqual(result["version"], first["version"])
        self.assertEqual(self.ctrl._room_names, {})

    async def test_wrong_floor_cache_is_rejected_when_device_returns_no_map(self):
        await self.ctrl.map()
        previous = self.ctrl._map_at
        self.ctrl._p.status.current_map = 2
        self.rpc.send_command.return_value = None
        self.assertEqual(await self.ctrl.map(), {"available": False, "floor_changed": True})
        self.assertEqual(self.ctrl._map_at, previous)
        with self.assertRaisesRegex(ValueError, "floor changed"):
            self.ctrl._require_map()
