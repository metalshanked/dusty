// Entry point: global button handling and start-up.

import { $, $$, closest, icon } from "./dom";
import { refreshMapOverlays } from "./map/core";
import {
  clearEditPicks, deleteSelected, discardEdits, endEdit, finishEdit, mergeRooms, refreshEditedMap, renameRoom, saveRestrictions,
  setEditMode, setEditTool, splitRoom, startEdit, undoEdit,
} from "./map/editor";
import { centerOnRobot } from "./map/panzoom";
import { get3D, setViewMode, show3D, syncViewChrome } from "./map/views";
import { renderFreshPanel } from "./freshness";
import { setNotify } from "./notify";
import { doAction, renderActions, renderStatus, setHomePasses, setModeValue } from "./panels";
import { logout, reconnect, refreshAuth } from "./session";
import { loadSettings, setChoice } from "./settings";
import { S, type EditTool, type ViewMode } from "./state";
import "./assistant";
import "./history";
import "./theme";




// Bring the robot into view, wherever it is: switch to Home, then center on it.
function showRobot(): void {
  if (S.tab !== "home") {
    location.assign("/#show-robot");
    return;
  }
  const m3 = get3D();
  if (S.viewMode === "3d" && m3) m3.centerOnRobot();
  else centerOnRobot();
}

document.addEventListener("click", async (e) => {
  const t = closest<HTMLButtonElement>(e.target, "button");
  if (!t) return;
  const ds = t.dataset;

  if (ds.view) return setViewMode(ds.view as ViewMode);
  if (ds.etool) return setEditTool(ds.etool as EditTool);
  if (ds.emode) return setEditMode(ds.emode === "rooms" ? "rooms" : "walls");
  if (ds.homePasses) return setHomePasses(Number(ds.homePasses));
  if (ds.repeat) {
    S.repeat = Number(ds.repeat);
    renderActions();
    return;
  }
  if (ds.cmode) return setModeValue("cleaning", ds.cmode, "set_cleaning_mode", { mode: ds.cmode });
  if (ds.fan) return setModeValue("fan", Number(ds.fan), "set_fan", { code: Number(ds.fan) });
  if (ds.water) return setModeValue("water", Number(ds.water), "set_water", { code: Number(ds.water) });
  if (ds.mop) return setModeValue("mop", Number(ds.mop), "set_mop", { code: Number(ds.mop) });
  if (ds.choice && ds.value) return setChoice(ds.choice, ds.value);
  if (ds.reset) {
    const name = ds.name ?? "part";
    if (!confirm(`Reset the ${name.toLowerCase()} counter? Do this after cleaning or replacing it.`)) return;
    try {
      await doAction("reset_consumable", { key: ds.reset }, { okMsg: `${name} reset` });
      void loadSettings();
    } catch {
      // toast shown
    }
    return;
  }
  if (ds.routine) {
    doAction("run_routine", { id: Number(ds.routine) }, { button: t }).catch(() => {});
    return;
  }

  const act = ds.act;
  if (!act) return;
  switch (act) {
    case "reload":
      return location.reload();
    case "logout":
      return logout();
    case "reconnect":
      return reconnect(t);
    case "show-robot":
      return showRobot();
    case "notify-on":
      await setNotify(true);
      return renderStatus();
    case "refresh-settings":
      return loadSettings();
    case "dismiss-update":
      S.updateDismissed = true;
      $("#update-banner").hidden = true;
      return;
    case "edit-start":
      return startEdit();
    case "edit-done":
      return finishEdit();
    case "edit-save":
      return saveRestrictions();
    case "edit-refresh":
      return refreshEditedMap();
    case "edit-undo":
      return undoEdit();
    case "edit-delete":
      return deleteSelected();
    case "edit-discard":
      return discardEdits();
    case "edit-clear":
      return clearEditPicks();
    case "room-rename":
      return renameRoom();
    case "room-merge":
      return mergeRooms();
    case "room-split":
      return splitRoom();
    case "clear-sel":
      return clearPicks();
    default:
      if (act === "stop" && S.status?.job && !confirm("Stop the current cleaning job?")) return;
      doAction(act, {}, { button: t }).catch(() => {});
  }
});

// Escape lets go of the rooms, zone or spot picked on the map (the editor has its own keys).
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || S.edit || S.tab !== "home" || document.querySelector("dialog[open]") || closest(e.target, "input, select, textarea")) return;
  if (!S.selected.length && !S.zone && !S.pin) return;
  clearPicks();
});

function clearPicks(): void {
  S.selected = [];
  S.zone = null;
  S.pin = null;
  S.drag = null; // a zone still being dragged out
  refreshMapOverlays();
  renderFreshPanel(); // its room rows show what's picked too
}

$<HTMLSelectElement>("#device-select").addEventListener("change", (e) => {
  const select = e.target as HTMLSelectElement;
  endEdit();
  if (S.edit) {
    select.value = S.duid ?? "";
    return;
  }
  try {
    localStorage.setItem("duid", select.value);
  } catch {
    // The URL fragment also preserves the selection when storage is disabled.
  }
  history.replaceState(null, "", "#" + new URLSearchParams({vacuum: select.value}));
  // Drop outstanding polls, decoded maps and controls belonging to the previous device.
  location.reload();
});

/* ---------------- start-up ---------------- */
window.addEventListener("beforeunload", (event) => {
  if (S.edit?.dirty) event.preventDefault();
});
syncViewChrome();
if (S.viewMode === "3d") void show3D();
$$("[data-icon]").forEach((el) => {
  el.innerHTML = icon(el.dataset.icon ?? "");
});
void refreshAuth();
