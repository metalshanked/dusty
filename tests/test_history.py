import io
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from PIL import Image, ImageDraw
from roborock.data.v1.v1_containers import CleanRecord

from history import History, Run, freshness, grid_from_map, run_preview
from maprender import SCALE, RenderedMap
from robot import DeviceController, RoborockService


def fixture_map():
    mask = Image.new("RGBA", (20, 12))
    ImageDraw.Draw(mask).rectangle((1, 1, 18, 10), fill=(4, 0, 0, 255))
    encoded = io.BytesIO()
    mask.save(encoded, "PNG")
    return RenderedMap(
        version="test", width=20 * SCALE, height=12 * SCALE, base_png=b"",
        mask_png=encoded.getvalue(), rooms={4: {}}, robot=None, charger=None, img_height=12,
        things={"path": [[[SCALE, 4 * SCALE], [18 * SCALE, 4 * SCALE]]],
                "mop_path": [[[SCALE, 7 * SCALE], [18 * SCALE, 7 * SCALE]]]},
    )


class CleaningHistoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.latest = int(time.time()) - 200
        self.previous = self.latest - 300
        self.older = self.previous - 300
        self.latest_record = CleanRecord(begin=self.latest, end=self.latest + 100, duration=100, complete=1, map_flag=1)
        self.summary = SimpleNamespace(
            records=[self.older, self.previous, self.latest],
            last_clean_record=self.latest_record, refresh=AsyncMock(), get_clean_record=AsyncMock(),
        )
        properties = SimpleNamespace(clean_summary=self.summary, status=SimpleNamespace(current_map=1))
        self.controller = DeviceController(SimpleNamespace(duid="fixture", v1_properties=properties))
        self.controller.status = AsyncMock(return_value={"state": "charging"})
        self.controller._capture_last_path = AsyncMock()

    async def test_unavailable_map_does_not_block_other_runs_and_can_retry(self):
        for begin in (self.previous, self.older):
            self.controller.history.add(Run(str(begin), begin, begin + 100, complete=True, map_flag=1))
        grid = grid_from_map(fixture_map())
        self.controller._archived_path = AsyncMock(side_effect=[TimeoutError(), grid, None, grid])
        await self.controller._history_tick()
        await self.controller._history_tick()
        await self.controller._history_tick()
        self.assertEqual([call.args[0] for call in self.controller._archived_path.await_args_list],
                         [self.latest, self.previous, self.older])
        self.assertIs(self.controller.history.get(str(self.previous)).grid, grid)
        self.assertIsNone(self.controller.history.get(str(self.latest)).grid)
        self.controller._history_retry[self.latest] = (1, time.monotonic() - 1)
        await self.controller._history_tick()
        self.assertIs(self.controller.history.get(str(self.latest)).grid, grid)
        self.assertTrue(self.controller.history.get(str(self.older)).complete)
        self.summary.get_clean_record.assert_not_awaited()

    async def test_running_robot_imports_chained_steps_and_keeps_latest_metadata(self):
        self.controller.status.return_value = {"state": "cleaning", "phase": "cleaning"}
        self.summary.get_clean_record.side_effect = lambda rid: CleanRecord(begin=rid, end=rid + 100, complete=1)
        self.controller._archived_path = AsyncMock()
        await self.controller._history_tick()
        await self.controller._history_tick()
        self.assertEqual([entry["id"] for entry in self.controller.cleaning_runs()],
                         [str(self.latest), str(self.previous), str(self.older)])
        self.assertTrue(all(entry["complete"] for entry in self.controller.cleaning_runs()))
        self.controller._capture_last_path.assert_not_awaited()
        self.controller._archived_path.assert_not_awaited()
        self.controller.status.return_value = {"state": "charging"}
        self.controller._archived_path.return_value = None
        await self.controller._history_tick()
        self.controller._capture_last_path.assert_awaited_once()

    async def test_history_map_is_available_without_a_live_floor(self):
        grid = grid_from_map(fixture_map())
        self.controller.history.add(Run(str(self.latest), self.latest, self.latest + 100, grid=grid, map_flag=1))
        self.controller._room_names, self.controller._room_names_flag = {4: "Test room"}, 1
        row = self.controller.cleaning_runs()[0]
        self.assertEqual(row["rooms"], ["Test room"])
        self.assertTrue(row["has_layout"])
        with Image.open(io.BytesIO(await self.controller.cleaning_run_map(row["id"]))) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.mode, "RGBA")
        self.assertIsNone(await self.controller.cleaning_run_map("missing"))
        grid.layout = None
        self.assertTrue(run_preview(grid).startswith(b"\x89PNG"))

    def test_unmapped_run_does_not_report_the_room_as_overdue(self):
        history = History(None)
        history.created -= 12 * 86400
        history.add(Run(str(self.latest), self.latest, self.latest + 100, complete=True, map_flag=1))
        result = freshness(history, fixture_map(), 1)
        room = result["rooms"][0]
        self.assertTrue(room["coverage_unknown"])
        self.assertIsNone(room["last_cleaned"])
        self.assertFalse(room["overdue"])
        self.assertTrue(result["runs"][0]["complete"])

    def test_history_survives_restart_and_is_separate_by_account_and_device(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = RoborockService(root / "temporary-a", history_dir=root / "history")
            first._session = {"email": "owner@example.invalid"}
            history = first._cleaning_history("fixture")
            grid = grid_from_map(fixture_map())
            history.add(Run(str(self.latest), self.latest, self.latest + 100, grid=grid))

            restarted = RoborockService(root / "temporary-b", history_dir=root / "history")
            restarted._session = {"email": "OWNER@example.invalid"}
            self.assertEqual(restarted._cleaning_history("fixture").runs[0].grid, grid)
            self.assertEqual(restarted._cleaning_history("other vacuum").runs, [])
            restarted._session = {"email": "someone-else@example.invalid"}
            self.assertEqual(restarted._cleaning_history("fixture").runs, [])
