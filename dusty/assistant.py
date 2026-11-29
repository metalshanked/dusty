"""Interpret Dusty's small local command vocabulary and bind previews to their targets."""

from dataclasses import dataclass
import hashlib
import json
import re
from typing import Any
import unicodedata

from pydantic import BaseModel, Field


class CommandText(BaseModel):
    text: str = Field(min_length=1, max_length=160)


class ConfirmedCommand(CommandText):
    confirmation: str = Field(pattern=r"^[0-9a-f]{64}$")


@dataclass
class CommandPlan:
    action: str
    params: dict[str, Any]
    title: str
    detail: str
    target: tuple

    @property
    def confirmation(self) -> str:
        data = (self.action, self.params, self.title, self.detail, self.target)
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    def preview(self) -> dict[str, str]:
        return {"title": self.title, "detail": self.detail, "confirmation": self.confirmation}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().strip()
    return " ".join(text.split())


def parse(text: str) -> tuple[str, str]:
    phrase = normalize(text).rstrip(".!?").strip()
    phrase = phrase.removeprefix("please ").removesuffix(" please").strip(", ")
    if re.fullmatch(r"(?:dock(?: the (?:robot|vacuum))?|(?:return|go|head)(?: back)? to (?:the )?dock|(?:return|go) home)", phrase):
        return "dock", ""
    room = re.fullmatch(r"(vacuum|clean) (.+)", phrase)
    if room:
        return room[1], room[2]
    raise ValueError("Try “vacuum the kitchen”, “clean the kitchen”, or “return to the dock”.")


def find_room(rooms, name):
    matches = [room for room in rooms if normalize(room["name"]) == name]
    if not matches and name.startswith("the "):
        matches = [room for room in rooms if normalize(room["name"]) == name[4:]]
    if len(matches) > 1:
        raise ValueError("More than one room has that name. Choose the intended room on the map.")
    if not matches:
        raise ValueError("Use the exact name of one room on the current floor.")
    return matches[0]


async def prepare_command(controller, text: str, *, refresh_map: bool = False) -> CommandPlan:
    kind, name = parse(text)
    status = await controller.status(force=True)
    if not status.get("connected"):
        raise ValueError("Connect to your vacuum before sending a command.")
    robot = status["name"]
    robot_id = status["duid"]
    if kind == "dock":
        return CommandPlan("dock", {}, "Return to the dock", f"Send {robot} to its dock.", (robot_id,))

    if status.get("job") or status.get("phase") not in {"idle", "docked"}:
        raise ValueError("Finish or stop the current job before starting a room clean.")
    floor_map = await controller.map(include_images=False, refresh=refresh_map)
    floor = floor_map.get("current_map")
    if not floor_map["available"] or floor_map.get("stale") or floor != status.get("map_flag"):
        raise ValueError("Wait for a current floor map, then preview the command again.")
    room = find_room(floor_map["rooms"], name)
    params = {"rooms": [room["id"]], "repeat": 1}
    mode = status.get("mode") or {}
    if kind == "vacuum":
        if "vacuum" not in mode.get("cleaning_options", []):
            raise ValueError("This vacuum does not report a Vacuum-only mode. Try “clean” with the current mode.")
        params["mode"] = "vacuum"
    floor_name = next((entry["name"] for entry in floor_map["maps"] if entry["flag"] == floor), None)
    location = f" on {floor_name}" if floor_name else " on the active floor"
    detail = f"{robot} will make one pass{location}."
    detail += (" Sets the robot’s cleaning mode to Vacuum." if kind == "vacuum"
               else " Uses the robot’s current cleaning mode.")
    return CommandPlan(
        "clean_rooms", params, f"{kind.capitalize()} {room['name']}", detail,
        (robot_id, floor, floor_map["edit_revision"], None if kind == "vacuum" else mode.get("cleaning")),
    )
