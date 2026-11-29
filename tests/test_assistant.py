from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from dusty.assistant import prepare_command


class AssistantTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.status = {"duid": "vacuum", "name": "Vacuum", "connected": True, "phase": "docked",
                       "map_flag": 0, "mode": {"cleaning": "vac_and_mop", "cleaning_options": ["vacuum"]}}
        self.floor = {"available": True, "current_map": 0, "maps": [{"flag": 0, "name": "Downstairs"}],
                      "edit_revision": "a", "rooms": [{"id": 16, "name": "Kitchen"}]}
        self.controller = SimpleNamespace(status=AsyncMock(return_value=self.status), map=AsyncMock(return_value=self.floor))

    async def test_dock_does_not_need_a_map(self):
        plan = await prepare_command(self.controller, "Go back to the dock.")
        self.assertEqual(plan.action, "dock")
        self.controller.map.assert_not_awaited()

    async def test_changed_floor_and_map_cannot_reuse_confirmation(self):
        old = await prepare_command(self.controller, "clean the kitchen")
        self.status["map_flag"] = 1
        with self.assertRaisesRegex(ValueError, "current floor map"):
            await prepare_command(self.controller, "clean the kitchen", refresh_map=True)
        self.floor["current_map"] = 1
        self.floor["edit_revision"] = "b"
        new = await prepare_command(self.controller, "clean kitchen", refresh_map=True)
        self.assertNotEqual(old.confirmation, new.confirmation)
        self.assertNotIn("mode", new.params)
        self.controller.map.assert_awaited_with(include_images=False, refresh=True)

    async def test_ambiguous_unknown_and_stale_rooms_are_rejected(self):
        self.floor["rooms"].append({"id": 17, "name": "  KITCHEN "})
        with self.assertRaisesRegex(ValueError, "More than one"):
            await prepare_command(self.controller, "vacuum the kitchen")
        with self.assertRaisesRegex(ValueError, "exact name"):
            await prepare_command(self.controller, "clean upstairs")
        self.floor["stale"] = True
        with self.assertRaisesRegex(ValueError, "current floor map"):
            await prepare_command(self.controller, "vacuum the kitchen")

    async def test_active_jobs_and_unsupported_mode_are_rejected_for_room_commands(self):
        self.status["job"] = True
        with self.assertRaisesRegex(ValueError, "current job"):
            await prepare_command(self.controller, "vacuum kitchen")
        self.status["job"] = False
        self.status["mode"]["cleaning_options"] = []
        with self.assertRaisesRegex(ValueError, "Vacuum-only"):
            await prepare_command(self.controller, "vacuum kitchen")
