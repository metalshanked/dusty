"""Commands belonging to one unlocked camera viewer."""

import asyncio
from contextlib import suppress
from time import monotonic

from roborock.data.camera import CameraQuality
from roborock.roborock_typing import RoborockCommand as Cmd


DIRECTIONS = {"forward": (.2, 0), "back": (-.2, 0), "left": (0, 1.05), "right": (0, -1.05)}
CRUISE_IDLE = {"idle", "charging", "charging_complete", "charger_disconnected"}


class CruiseError(ValueError):
    """A destination or movement issue that can be shown in the viewer."""


def supports_pet_search(device):
    flags = getattr(getattr(device, "device_info", None), "new_feature_set", None)
    return bool(isinstance(flags, str) and flags and all(c in "0123456789abcdefABCDEF" for c in flags)
                and int(flags, 16) & ((1 << 48) | (1 << 50)))


class ViewerControls:
    def __init__(self, ctrl):
        self.ctrl = ctrl
        self.props = ctrl.device.v1_properties
        self.voice = False
        self.steering = False
        self.sequence = 0
        self.cruise_started = None
        self.cruise_moving = False

    async def command(self, cmd, params=None):
        reply = await self.props.command.send(cmd, params)
        if reply not in ({}, ["ok"], "ok"):
            raise ValueError("The vacuum declined the command.")

    async def state(self):
        await self.props.status.refresh()
        return getattr(self.props.status.state, "name", None)

    async def apply(self, action, value):
        if action == "quality":
            await self.props.camera.set_quality(CameraQuality(value))
        elif action == "voice" and type(value) is bool:
            if value and not self.voice:
                try:
                    await self.props.camera.start_voice_chat()
                except (Exception, asyncio.CancelledError):
                    with suppress(Exception):
                        await asyncio.wait_for(self.props.camera.stop_voice_chat(), 3)
                    raise
                self.voice = True
            elif not value and self.voice:
                await self.props.camera.stop_voice_chat()
                self.voice = False
        else:
            async with self.ctrl.write_lock:
                return await self.motion(action, value)

    async def start_cruise(self, target):
        if self.steering or self.cruise_started is not None:
            raise CruiseError("End the current movement before starting a cruise.")
        if not isinstance(target, dict) or not isinstance(target.get("revision"), str):
            raise CruiseError("Reload the cruise map and choose a destination.")
        try:
            await self.ctrl.check_edit_revision(target["revision"])
        except ValueError:
            raise CruiseError("The floor map changed. Reload the map and choose a destination.") from None
        status = self.props.status
        if (getattr(status.state, "name", None) not in CRUISE_IDLE or getattr(status, "in_cleaning", 0)
                or getattr(status, "error_code", 0)):
            raise CruiseError("Cruise needs an idle vacuum with no active task or error.")
        try:
            point = self.ctrl._require_map().cruise_target(target.get("x"), target.get("y"))
        except ValueError as exc:
            raise CruiseError(str(exc)) from exc
        self.cruise_started = monotonic()
        self.cruise_moving = False
        try:
            await self.command(Cmd.APP_GOTO_TARGET, list(point))
        except ValueError:
            self.cruise_started = None
            raise CruiseError("The vacuum declined this destination.") from None
        except (Exception, asyncio.CancelledError):
            # A lost acknowledgement can follow a successful dispatch.
            with suppress(Exception):
                await asyncio.wait_for(self.stop_cruise(), 3)
            raise

    async def stop_cruise(self):
        if self.cruise_started is not None:
            await self.command(Cmd.STOP_GOTO_TARGET)
            self.cruise_started = None

    async def cruise_status(self):
        if self.cruise_started is None:
            return "ended"
        state = await self.state()
        if state == "going_to_target":
            self.cruise_moving = True
            return "moving"
        if state and (self.cruise_moving or monotonic() - self.cruise_started > 15):
            self.cruise_started = None
            return "ended"
        return "pending"

    async def motion(self, action, value):
        if action == "cruise":
            await self.start_cruise(value)
        elif action == "stop-cruise":
            await self.stop_cruise()
        elif action == "cruise-status":
            return await self.cruise_status()
        elif action in {"pet", "steering"} and self.cruise_started is not None:
            raise CruiseError("Stop the cruise before switching controls.")
        elif action == "steering" and type(value) is bool:
            if value and not self.steering:
                if await self.state() not in {"idle", "charging", "charging_complete", "charger_disconnected"}:
                    raise ValueError("Steering requires an idle vacuum.")
                await self.command(Cmd.APP_RC_START)
                self.sequence = 0
                self.steering = True
            elif not value and self.steering:
                await self.command(Cmd.APP_RC_END)
                self.steering = False
        elif action == "move" and self.steering and value in DIRECTIONS:
            if await self.state() not in {"remote_control_active", "manual_mode"}:
                raise ValueError("The vacuum is not ready for steering.")
            speed, turn = DIRECTIONS[value]
            self.sequence += 1
            await self.command(Cmd.APP_RC_MOVE, [{"velocity": speed, "omega": turn, "duration": 350, "seqnum": self.sequence}])
        elif action == "pet" and not self.steering and supports_pet_search(self.ctrl.device):
            if await self.state() not in {"idle", "charging", "charging_complete"}:
                raise ValueError("Pet search requires an idle vacuum.")
            await self.command(Cmd.APP_START_PET_PATROL)
        elif action == "dock":
            if self.steering:
                await self.command(Cmd.APP_RC_END)
                self.steering = False
            await self.ctrl.action("dock", {})
            self.cruise_started = None
        else:
            raise ValueError("This camera control is unavailable.")

    async def close(self):
        if self.cruise_started is not None:
            with suppress(Exception):
                await asyncio.wait_for(self.apply("stop-cruise", None), 5)
        if self.steering:
            with suppress(Exception):
                await asyncio.wait_for(self.apply("steering", False), 5)
        if self.voice:
            with suppress(Exception):
                await asyncio.wait_for(self.apply("voice", False), 5)
