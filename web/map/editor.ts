/* Map editing.
   Walls & zones are staged here and saved together, because the robot's
   save_map replaces the whole set. Edits are kept in robot millimetres so they
   stay put even if the map image changes size while you edit. Room merges and
   splits and renames go to the robot one at a time. */

import { api, devicePath } from "../api";
import { $, $$, closest, errorMessage, esc, icon, pct, toast } from "../dom";
import { doAction } from "../panels";
import { pollMap } from "../session";
import { S, type EditItem, type EditState, type EditTool, type Pt } from "../state";
import type { MapPayload, Point, RestrictionType } from "../types";
import { refreshMapOverlays, renderMapFoot, roomAt, toBase } from "./core";
import { inner, shapesSvg } from "./elements";
import { applyView } from "./panzoom";
import { setViewMode } from "./views";

const EDIT_LIMIT = 68; // corner points the robot can store
const RESTRICTION_LABEL: Record<RestrictionType, string> = { wall: "Invisible wall", no_go: "No-go zone", no_mop: "No-mop zone", threshold: "Threshold" };
const EDIT_TOOLS: Record<"walls" | "rooms", [EditTool, string, string][]> = {
  walls: [["select", "pointer", "Select"], ["wall", "wall", "Invisible wall"], ["no_go", "ban", "No-go zone"], ["no_mop", "drop-off", "No-mop zone"], ["threshold", "wall", "Threshold"]],
  rooms: [["rename", "pencil", "Rename"], ["merge", "merge", "Merge"], ["split", "scissors", "Split"]],
};
const editBusy = (ed: EditState) => ed.saving || !!ed.awaiting;

export type EditGesture =
  | { type: "edit-draft" }
  | { type: "edit-line"; a: Pt; x0: number; y0: number }
  | { type: "edit-handle"; index: number; before: string; x0: number; y0: number; moved: boolean }
  | { type: "edit-move"; start: Point; orig: Pt[]; before: string; x0: number; y0: number; moved: boolean };

/* ---- coordinates ---- */

function mmToPx(x: number, y: number): Pt {
  const f = S.map?.frame;
  if (!f) return [0, 0];
  return [(x / f.mm - f.left) * f.scale, (f.height - (y / f.mm - f.top) - 1) * f.scale];
}

export function pxToMm(x: number, y: number): Pt {
  const f = S.map?.frame;
  if (!f) return [0, 0];
  return [Math.round((x / f.scale + f.left) * f.mm), Math.round((f.top + f.height - 1 - y / f.scale) * f.mm)];
}

/** A wall or zone's corners in base-image pixels. */
export function itemPx(it: { mm: number[] }): Pt[] {
  const pts: Pt[] = [];
  for (let i = 0; i < it.mm.length; i += 2) pts.push(mmToPx(it.mm[i], it.mm[i + 1]));
  return pts;
}

const setItemPx = (it: EditItem, pts: Pt[]) => {
  it.mm = pts.flatMap(([x, y]) => pxToMm(x, y));
};
const pointsUsed = (items: EditItem[]) => items.reduce((n, it) => n + (it.type === "threshold" ? 0 : it.type === "wall" ? 2 : 4), 0);
const roomName = (id: number) => S.map?.rooms.find((r) => r.id === id)?.name || `Room ${id}`;
const selectedItem = (): EditItem | undefined => (S.edit ? S.edit.items.find((i) => i.id === S.edit?.sel) : undefined);

export const copyRestrictions = (): EditItem[] => (S.map?.restrictions ?? []).map((r) => ({ id: r.id, type: r.type, mm: [...r.mm] }));

function rectPx(x0: number, y0: number, x1: number, y1: number): Pt[] {
  const l = Math.min(x0, x1);
  const r = Math.max(x0, x1);
  const t = Math.min(y0, y1);
  const b = Math.max(y0, y1);
  return [[l, t], [r, t], [r, b], [l, b]];
}

function isAxisRect(pts: Pt[]): boolean {
  if (pts.length !== 4) return false;
  const near = (a: number, b: number) => Math.abs(a - b) < 0.75;
  const [a, b, c, d] = pts;
  return (
    (near(a[1], b[1]) && near(b[0], c[0]) && near(c[1], d[1]) && near(d[0], a[0])) ||
    (near(a[0], b[0]) && near(b[1], c[1]) && near(c[0], d[0]) && near(d[1], a[1]))
  );
}

const canResize = (it: EditItem) => it.type === "wall" || (it.type !== "threshold" && isAxisRect(itemPx(it)));

/* ---- entering and leaving ---- */

export function syncInnerClasses(): void {
  const e = S.edit;
  inner.classList.toggle("rooms", e ? e.mode === "rooms" && e.tool !== "split" : S.tool === "rooms");
  inner.classList.toggle("draw", !e && S.tool === "zone");
  inner.classList.toggle("goto", !e && S.tool === "goto");
  inner.classList.toggle("editing", !!e && e.mode === "walls");
  inner.classList.toggle("drawing", !!e && (e.mode === "walls" ? e.tool !== "select" : e.tool === "split"));
}

export function startEdit(): void {
  if (!S.map) {
    toast("The map is still loading. Try again in a moment.");
    return;
  }
  if (S.viewMode === "3d") setViewMode("2d");
  if (!S.map.frame) {
    toast("Restart the app to turn on map editing", true);
    return;
  }
  const ph = S.status?.phase;
  if (ph === "cleaning" || ph === "returning") {
    toast("Pause or dock the robot to edit the map");
    return;
  }
  S.edit = {
    revision: S.map.edit_revision, mode: "rooms", tool: "rename", items: copyRestrictions(), sel: null,
    dirty: false, history: [], rooms: [], line: null, draft: null, drag: false, saving: false,
    awaiting: null, closeOnConfirmation: false,
  };
  S.selected = [];
  S.zone = null;
  S.pin = null;
  S.hover = 0;
  renderEditChrome();
  applyView();
  refreshMapOverlays();
}

export function endEdit(force = false): void {
  if (!S.edit) return;
  if (!force && S.edit.saving) return;
  if (!force && S.edit.dirty && !confirm("Discard your unsaved wall and zone changes?")) return;
  if (roomDialog.open) roomDialog.close();
  S.edit = null;
  S.hover = 0;
  renderEditChrome();
  applyView();
  refreshMapOverlays();
}

export async function finishEdit(): Promise<void> {
  const ed = S.edit;
  if (!ed || ed.saving) return;
  if (ed.awaiting) {
    ed.closeOnConfirmation = true;
    renderEditChrome();
    refreshEditedMap();
    return;
  }
  if (ed.dirty) return saveRestrictions(true);
  endEdit(true);
}

export function setEditMode(mode: "walls" | "rooms"): void {
  const ed = S.edit;
  if (!ed || editBusy(ed) || mode === ed.mode) return;
  if (mode === "rooms" && ed.dirty) {
    toast("Save or discard your wall and zone changes first");
    return;
  }
  if (mode === "walls") ed.items = copyRestrictions();
  Object.assign(ed, { mode, tool: EDIT_TOOLS[mode][0][0], sel: null, rooms: [], line: null, draft: null, history: [] });
  renderEditChrome();
  applyView();
  refreshMapOverlays();
}

export function setEditTool(tool: EditTool): void {
  const ed = S.edit;
  if (!ed || editBusy(ed) || ed.tool === tool) return;
  Object.assign(ed, { tool, draft: null, line: null });
  if (ed.mode === "rooms") ed.rooms = [];
  if (tool !== "select") ed.sel = null;
  renderEditChrome();
  applyView();
  refreshMapOverlays();
}

function renderEditChrome(): void {
  const e = S.edit;
  $("#head-normal").hidden = !!e;
  $("#head-edit").hidden = !e;
  $("#view-modes").hidden = !!e;
  $("#map-title").textContent = e ? "Edit map" : "Map";
  $("#map-card").classList.toggle("is-editing", !!e);
  const tools = $("#edit-tools");
  tools.hidden = !e;
  if (e) {
    $$("#edit-modes button").forEach((b) => {
      b.classList.toggle("active", b.dataset.emode === e.mode);
      b.setAttribute("aria-pressed", String(b.dataset.emode === e.mode));
      (b as HTMLButtonElement).disabled = editBusy(e);
    });
    if (tools.dataset.mode !== e.mode) {
      tools.dataset.mode = e.mode;
      tools.innerHTML = EDIT_TOOLS[e.mode]
        .map(([t, ic, label]) => `<button type="button" data-etool="${t}">${icon(ic)}<span>${label}</span></button>`)
        .join("");
    }
    $$<HTMLButtonElement>("#edit-tools button").forEach((button) => {
      const active = button.dataset.etool === e.tool;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
      button.disabled = editBusy(e) || (button.dataset.etool === "threshold" && !S.map?.threshold_editing);
      if (button.dataset.etool === "threshold") button.title = S.map?.threshold_editing ? "Draw across a physical sill" : "Threshold editing unavailable on this floor";
    });
    const done = $<HTMLButtonElement>("[data-act=edit-done]");
    const finishing = e.closeOnConfirmation && !!e.awaiting;
    done.disabled = e.saving || finishing;
    done.textContent = e.saving ? "Saving…" : finishing ? "Confirming…" : "Done editing";
  }
  syncInnerClasses();
}

/* ---- drawing walls and zones ---- */

export function renderShapes(): void {
  const m = S.map;
  if (!m?.frame) {
    shapesSvg.innerHTML = "";
    return;
  }
  const k = (inner.offsetWidth / m.width) * S.view.s || 1;
  const e = S.edit;
  const editing = !!e && e.mode === "walls";
  let svg = "";
  for (const it of e ? e.items : m.restrictions) {
    const pts = itemPx(it);
    const cls = `shape ${it.type}${editing && e?.sel === it.id ? " sel" : ""}`;
    if (it.type === "wall") {
      const [[x0, y0], [x1, y1]] = pts;
      const xy = `x1="${x0}" y1="${y0}" x2="${x1}" y2="${y1}"`;
      svg += `<g class="${cls}" data-rid="${esc(it.id)}"><line class="hit" ${xy}/><line class="stroke" ${xy}/></g>`;
    } else {
      svg += `<g class="${cls}" data-rid="${esc(it.id)}"><polygon points="${pts.map((p) => p.join(",")).join(" ")}"/></g>`;
    }
  }
  const sel = editing ? selectedItem() : undefined;
  if (sel && canResize(sel)) {
    itemPx(sel).forEach(([x, y], i) => {
      svg += `<circle class="handle" data-handle="${i}" cx="${x}" cy="${y}" r="${7 / k}"/>`;
    });
  }
  if (e?.draft) {
    const { type, a, b } = e.draft;
    svg +=
      type === "wall"
        ? `<g class="shape wall draft"><line class="stroke" x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}"/></g>`
        : `<g class="shape ${type} draft"><polygon points="${rectPx(a[0], a[1], b[0], b[1]).map((p) => p.join(",")).join(" ")}"/></g>`;
  }
  if (e?.line) {
    const [[x0, y0], [x1, y1]] = e.line;
    svg += `<line class="split-line" x1="${x0}" y1="${y0}" x2="${x1}" y2="${y1}"/>`;
  }
  shapesSvg.innerHTML = svg;

  const del = $("#shape-delete");
  del.hidden = !sel || !!e?.drag;
  if (sel) {
    const pts = itemPx(sel);
    Object.assign(del.style, {
      left: pct(Math.max(...pts.map((p) => p[0])), m.width),
      top: pct(Math.min(...pts.map((p) => p[1])), m.height),
    });
  }
}

export function refreshEdit(): void {
  renderShapes();
  renderMapFoot();
}

const snapshot = () => JSON.stringify(S.edit?.items ?? []);

function pushHistory(snap: string): void {
  if (!S.edit) return;
  S.edit.history.push(snap);
  if (S.edit.history.length > 50) S.edit.history.shift();
}

export function undoEdit(): void {
  const ed = S.edit;
  const prev = ed?.history.pop();
  if (!ed || prev === undefined) return;
  ed.items = JSON.parse(prev) as EditItem[];
  ed.sel = null;
  ed.dirty = ed.history.length > 0;
  refreshEdit();
}

export function deleteSelected(): void {
  const ed = S.edit;
  if (!ed?.sel) return;
  pushHistory(snapshot());
  ed.items = ed.items.filter((i) => i.id !== ed.sel);
  ed.sel = null;
  ed.dirty = true;
  refreshEdit();
}

export function discardEdits(): void {
  if (!S.edit || !confirm("Discard your unsaved wall and zone changes?")) return;
  Object.assign(S.edit, { items: copyRestrictions(), sel: null, dirty: false, history: [] });
  refreshEdit();
}

export function clearEditPicks(): void {
  if (!S.edit) return;
  Object.assign(S.edit, { rooms: [], line: null });
  refreshMapOverlays();
}

/* ---- gestures (called from the map's pointer handling) ---- */

/** Start an edit gesture, or return null to let the map pan. */
export function editPointerDown(e: PointerEvent): EditGesture | null {
  const ed = S.edit;
  if (!ed || editBusy(ed)) return null;
  const p = toBase(e);
  if (ed.mode === "rooms") {
    return ed.tool === "split" ? { type: "edit-line", a: [p.x, p.y], x0: e.clientX, y0: e.clientY } : null;
  }
  if (ed.tool !== "select") {
    if (S.map?.no_carpet_zones) return null;
    const type = ed.tool as RestrictionType;
    if (type === "threshold" && !S.map?.threshold_editing) return null;
    if (type !== "threshold" && pointsUsed(ed.items) + (type === "wall" ? 2 : 4) > EDIT_LIMIT) {
      toast("The robot can't store more walls or zones. Delete one first.");
      return null;
    }
    ed.draft = { type, a: [p.x, p.y], b: [p.x, p.y] };
    return { type: "edit-draft" };
  }
  const handle = closest(e.target, "[data-handle]");
  if (handle && ed.sel) {
    return { type: "edit-handle", index: Number(handle.dataset.handle), before: snapshot(), x0: e.clientX, y0: e.clientY, moved: false };
  }
  const shape = closest<SVGElement>(e.target, "[data-rid]");
  if (shape) {
    ed.sel = shape.dataset.rid ?? null;
    refreshEdit();
    const it = selectedItem();
    if (!it) return null;
    return { type: "edit-move", start: p, orig: itemPx(it), before: snapshot(), x0: e.clientX, y0: e.clientY, moved: false };
  }
  if (ed.sel) {
    ed.sel = null;
    refreshEdit();
  }
  return null;
}

export function editPointerMove(e: PointerEvent, g: EditGesture): void {
  const ed = S.edit;
  if (!ed) return;
  const p = toBase(e);
  if (g.type === "edit-draft") {
    if (ed.draft) ed.draft.b = [p.x, p.y];
    renderShapes();
    return;
  }
  if (g.type === "edit-line") {
    ed.line = [g.a, [p.x, p.y]];
    renderShapes();
    return;
  }
  if (!g.moved && Math.hypot(e.clientX - g.x0, e.clientY - g.y0) < 3) return;
  g.moved = true;
  ed.drag = true;
  const it = selectedItem();
  if (!it) return;
  if (g.type === "edit-move") {
    const dx = p.x - g.start.x;
    const dy = p.y - g.start.y;
    setItemPx(it, g.orig.map(([x, y]): Pt => [x + dx, y + dy]));
  } else if (it.type === "wall") {
    const pts = itemPx(it);
    pts[g.index] = [p.x, p.y];
    setItemPx(it, pts);
  } else {
    // Resize the rectangle from the corner opposite the one being dragged.
    const pts = itemPx(it);
    const [ox, oy] = pts[(g.index + 2) % 4];
    const r = rectPx(ox, oy, p.x, p.y);
    setItemPx(it, r);
    g.index = r.reduce((best, q, i) => (Math.hypot(q[0] - p.x, q[1] - p.y) < Math.hypot(r[best][0] - p.x, r[best][1] - p.y) ? i : best), 0);
  }
  renderShapes();
}

export function editPointerUp(e: PointerEvent, g: EditGesture): void {
  const ed = S.edit;
  const m = S.map;
  if (!ed || !m) return;
  ed.drag = false;
  if (g.type === "edit-draft") {
    const draft = ed.draft;
    ed.draft = null;
    if (!draft) return;
    const { type, a, b } = draft;
    const min = (0.3 / 0.05) * m.scale; // 30cm
    const ok = type === "wall" || type === "threshold" ? Math.hypot(b[0] - a[0], b[1] - a[1]) >= min : Math.abs(b[0] - a[0]) >= min && Math.abs(b[1] - a[1]) >= min;
    if (!ok) {
      toast(type === "wall" ? "Drag a little further to draw a wall" : "Drag a little further to draw a zone");
      refreshEdit();
      return;
    }
    pushHistory(snapshot());
    const it: EditItem = { id: `new-${Date.now()}`, type, mm: [] };
    setItemPx(it, type === "wall" ? [a, b] : rectPx(a[0], a[1], b[0], b[1]));
    if (type === "threshold") {
      const [ax, ay] = pxToMm(...a);
      const [bx, by] = pxToMm(...b);
      const length = Math.hypot(bx - ax, by - ay);
      const dx = (ay - by) * 57 / length;
      const dy = (bx - ax) * 57 / length;
      it.mm = [ax + dx, ay + dy, bx + dx, by + dy, bx - dx, by - dy, ax - dx, ay - dy].map(Math.round);
    }
    ed.items.push(it);
    Object.assign(ed, { sel: it.id, tool: "select", dirty: true });
    renderEditChrome();
    refreshEdit();
    return;
  }
  if (g.type === "edit-line") {
    const p = toBase(e);
    if (Math.hypot(e.clientX - g.x0, e.clientY - g.y0) < 6) {
      // A tap picks the room to split.
      ed.line = null;
      const id = roomAt(p);
      ed.rooms = id ? [id] : [];
    } else {
      ed.line = [g.a, [p.x, p.y]];
      if (!ed.rooms.length) {
        const id = roomAt({ x: (g.a[0] + p.x) / 2, y: (g.a[1] + p.y) / 2 });
        if (id) ed.rooms = [id];
      }
    }
    refreshMapOverlays();
    return;
  }
  if (g.moved) {
    pushHistory(g.before);
    ed.dirty = true;
  }
  refreshEdit();
}

/* ---- footer ---- */

export function renderEditFoot(): void {
  const ed = S.edit;
  const m = S.map;
  if (!ed || !m) return;
  const foot = $("#map-foot");
  if (editBusy(ed)) {
    foot.innerHTML = `<span class="hint" role="status">${ed.saving ? "Saving the map change…" : "Waiting for the updated map from Roborock…"}</span>
      ${ed.awaiting ? '<button class="btn-soft btn-secondary" data-act="edit-refresh">Refresh map</button>' : ""}`;
    return;
  }
  if (ed.mode === "walls") {
    const it = selectedItem();
    const hint =
      ed.tool === "threshold" ? "Draw a line across a physical doorway sill."
      : ed.tool === "wall" ? "Drag across the map to draw an invisible wall. The robot won't cross it."
      : ed.tool === "no_go" ? "Drag to draw a no-go zone. The robot stays out of it."
      : ed.tool === "no_mop" ? "Drag to draw a no-mop zone. The robot vacuums there but won't mop."
      : it ? `${RESTRICTION_LABEL[it.type]} selected. Drag to move it${canResize(it) ? ", drag the dots to resize" : ""}, or delete it.`
      : "Click a wall or zone to change it, or pick a tool to add one.";
    const warn = m.no_carpet_zones
      ? `<div class="edit-warn">${icon("alert")}Edit restrictions in the Roborock app to preserve your no-carpet zones.</div>`
      : "";
    foot.innerHTML = `${warn}<span class="hint">${hint}</span>
      <div class="foot-actions">
        <span class="budget" title="The robot stores at most ${EDIT_LIMIT} corner points: a wall uses 2, a zone uses 4">${pointsUsed(ed.items)}/${EDIT_LIMIT} points</span>
        ${ed.history.length ? `<button class="btn-soft" data-act="edit-undo" title="Undo (⌘Z)">${icon("undo")}Undo</button>` : ""}
        ${ed.dirty ? `<button class="btn-soft" data-act="edit-discard">Discard</button>` : ""}
        <button class="btn-small-primary" data-act="edit-save" ${ed.dirty && !m.no_carpet_zones ? "" : "disabled"}>Save to robot</button>
      </div>`;
    return;
  }
  let html = "";
  if (ed.tool === "rename") {
    const picked = ed.rooms[0];
    const inFocus = document.activeElement?.id === "map-edit-room";
    foot.innerHTML = `<span class="hint">Select a room on the map or from the list.</span>
      <div class="foot-actions room-rename-actions">
        <select class="map-select" id="map-edit-room" aria-label="Room to rename" ${m.rooms.length ? "" : "disabled"}>
          <option value="">Choose a room</option>
          ${m.rooms.map(({id, name}) => `<option value="${id}" ${id === picked ? "selected" : ""}>${esc(name)}</option>`).join("")}
        </select>
        <button class="btn-small-primary" data-act="room-rename" ${picked === undefined ? "disabled" : ""}>Rename room</button>
      </div>`;
    if (inFocus) $("#map-edit-room").focus();
    return;
  } else if (ed.tool === "merge") {
    html =
      ed.rooms.length === 2
        ? `<span class="hint"><b>${esc(roomName(ed.rooms[0]))}</b> + <b>${esc(roomName(ed.rooms[1]))}</b></span>
         <div class="foot-actions"><button class="btn-soft" data-act="edit-clear">Clear</button><button class="btn-small-primary" data-act="room-merge">Merge rooms</button></div>`
        : `<span class="hint">Click two rooms next to each other to merge them into one.</span>`;
  } else if (ed.tool === "split") {
    html =
      ed.line && ed.rooms.length
        ? `<span class="hint">Split <b>${esc(roomName(ed.rooms[0]))}</b> along the line.</span>
         <div class="foot-actions"><button class="btn-soft" data-act="edit-clear">Redraw</button><button class="btn-small-primary" data-act="room-split">Split room</button></div>`
        : `<span class="hint">Drag a line straight across the room you want to split, from wall to wall.</span>`;
  }
  foot.innerHTML = html;
}

/* ---- rooms ---- */

export function editRoomClick(e: MouseEvent, p: Point): void {
  const ed = S.edit;
  if (!ed || editBusy(ed)) return;
  if (ed.mode !== "rooms" || ed.tool === "split") return;
  const label = closest(e.target, "[data-room]");
  const id = label ? Number(label.dataset.room) : roomAt(p);
  if (!id) return;
  if (ed.tool === "merge") {
    const i = ed.rooms.indexOf(id);
    if (i >= 0) ed.rooms.splice(i, 1);
    else {
      ed.rooms.push(id);
      if (ed.rooms.length > 2) ed.rooms.shift();
    }
  } else {
    ed.rooms = ed.rooms[0] === id ? [] : [id];
  }
  refreshMapOverlays();

}

$("#map-foot").addEventListener("change", (event) => {
  const select = closest<HTMLSelectElement>(event.target, "#map-edit-room");
  const ed = S.edit;
  if (!select || !ed || editBusy(ed)) return;
  ed.rooms = select.value ? [Number(select.value)] : [];
  refreshMapOverlays();
});

export function updateEditFromMap(map: MapPayload): void {
  const ed = S.edit;
  if (!ed || map.stale || ed.saving) return;
  if (ed.awaiting) {
    if (!ed.awaiting(map)) return;
    ed.awaiting = null;
    ed.items = copyRestrictions();
    toast("Map change confirmed.");
    if (ed.closeOnConfirmation) {
      endEdit(true);
      return;
    }
    renderEditChrome();
  }
  if (!ed.dirty && !ed.line && !ed.rooms.length && !ed.draft && !ed.drag && !roomDialog.open) {
    ed.revision = map.edit_revision;
  }
}

export function refreshEditedMap(): void {
  void pollMap(true, true);
}

async function saveMapEdit(
  ed: EditState, write: () => Promise<unknown>, confirmed: (map: MapPayload) => boolean,
  closeOnConfirmation = false,
): Promise<void> {
  ed.saving = true;
  renderEditChrome();
  renderEditFoot();
  try {
    await write();
  } finally {
    ed.saving = false;
    if (ed === S.edit) {
      renderEditChrome();
      renderEditFoot();
    }
  }
  if (ed !== S.edit) return;
  Object.assign(ed, { dirty: false, sel: null, history: [], rooms: [], line: null, awaiting: confirmed, closeOnConfirmation });
  if (roomDialog.open) roomDialog.close();
  if (S.map) updateEditFromMap(S.map);
  renderEditChrome();
  refreshMapOverlays();
  for (const delay of [0, 800, 2500, 6000]) {
    setTimeout(() => { if (S.edit === ed && ed.awaiting) refreshEditedMap(); }, delay);
  }
}

export async function saveRestrictions(closeOnConfirmation = false): Promise<void> {
  const ed = S.edit;
  if (!ed || editBusy(ed) || !ed.dirty) return;
  if (S.map?.no_carpet_zones) {
    toast("Edit restrictions in the Roborock app to preserve your no-carpet zones.", true);
    return;
  }
  const items = ed.items.map(({ type, mm }) => ({ type, mm }));
  const key = (list: typeof items) => list.map(({type, mm}) => {
    const points = mm.flatMap((x, i) => i % 2 ? [] : [`${x},${mm[i + 1]}`]);
    return `${type}:${points.sort().join(";")}`;
  }).sort().join("|");
  const expected = key(items);
  const before = copyRestrictions();
  const isThreshold = (item: {type: RestrictionType}) => item.type === "threshold";
  const thresholds = items.filter(isThreshold);
  const restrictions = items.filter(item => !isThreshold(item));
  const thresholdChanged = key(thresholds) !== key(before.filter(isThreshold));
  if (thresholdChanged && key(restrictions) !== key(before.filter(item => !isThreshold(item)))) {
    toast("Save threshold edits separately from walls and zones.", true);
    return;
  }
  try {
    await saveMapEdit(ed, () => thresholdChanged
      ? doAction("save_thresholds", { revision: ed.revision, items: thresholds.map(item => item.mm) }, { quiet: true })
      : doAction("save_restrictions", { revision: ed.revision, items: restrictions }, { quiet: true }),
      (map) => key(map.restrictions) === expected, closeOnConfirmation);
  } catch {
    // The action reports the robot's error and the draft stays open.
  }
}

const roomDialog = $<HTMLDialogElement>("#map-edit-dialog");
const roomInput = $<HTMLInputElement>("#map-edit-name");
const roomConfirm = $<HTMLButtonElement>("#map-edit-confirm");
const roomCancel = $<HTMLButtonElement>("#map-edit-cancel");
const roomStatus = $("#map-edit-dialog-status");
let roomWrite: ((name: string) => Promise<void>) | null = null;
let roomInitialName: string | null = null;
let roomDialogVersion = 0;

function updateRoomSubmit(): void {
  const name = roomInput.value.trim();
  roomConfirm.disabled = !roomWrite || !!S.edit?.saving ||
    (roomInitialName !== null && (!name || name === roomInitialName));
}

function openRoomDialog(title: string, detail: string, submit: string, name: string | null = null): void {
  roomDialogVersion += 1;
  roomWrite = null;
  roomInitialName = name;
  $("#map-edit-dialog-title").textContent = title;
  $("#map-edit-dialog-detail").textContent = detail;
  $("#map-edit-name-field").hidden = name === null;
  roomInput.value = name ?? "";
  roomInput.disabled = name === null;
  roomInput.required = name !== null;
  roomStatus.textContent = "";
  roomConfirm.textContent = submit;
  roomCancel.disabled = false;
  updateRoomSubmit();
  roomDialog.showModal();
  if (name !== null) {
    roomInput.focus();
    roomInput.select();
  } else roomCancel.focus();
}

roomInput.addEventListener("input", updateRoomSubmit);
roomCancel.addEventListener("click", () => roomDialog.close());
roomDialog.addEventListener("cancel", (event) => { if (S.edit?.saving) event.preventDefault(); });
$("#map-edit-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!roomWrite || roomConfirm.disabled) return;
  const name = roomInput.value.trim();
  roomConfirm.disabled = roomCancel.disabled = roomInput.disabled = true;
  roomStatus.textContent = "Saving to Roborock…";
  try {
    await roomWrite(name);
  } catch (error) {
    roomStatus.textContent = errorMessage(error);
  } finally {
    roomCancel.disabled = false;
    roomInput.disabled = roomInitialName === null;
    updateRoomSubmit();
  }
});

export async function renameRoom(): Promise<void> {
  const ed = S.edit;
  const floor = S.map?.current_map;
  if (!ed || editBusy(ed) || ed.rooms.length !== 1) return;
  const [segment] = ed.rooms;
  const original = roomName(segment);
  openRoomDialog("Rename room", `Rename ${original} on the active floor. The name syncs to Roborock.`, "Save name", original);
  const version = roomDialogVersion;
  const stillOpen = () => roomDialog.open && version === roomDialogVersion && S.edit === ed && ed.rooms[0] === segment;
  if (floor == null) {
    roomStatus.textContent = "Wait for the vacuum to identify the active floor, then try again.";
    return;
  }
  const path = devicePath("room-name");
  roomStatus.textContent = "Checking the room with Roborock…";
  try {
    const {room_id} = await api<{room_id: string}>(`${path}?floor=${floor}&segment=${segment}`);
    if (!stillOpen()) return;
    roomStatus.textContent = "";
    roomWrite = (name) => saveMapEdit(ed,
      () => api(path, { method: "POST", body: { segment, room_id, name, floor, revision: ed.revision } }),
      (map) => map.rooms.some((room) => room.id === segment && (room.name === name || room.original === name)));
    updateRoomSubmit();
  } catch (error) {
    if (stillOpen()) roomStatus.textContent = errorMessage(error);
  }
}

export function mergeRooms(): void {
  const ed = S.edit;
  if (!ed || editBusy(ed) || ed.rooms.length !== 2) return;
  const [a, b] = ed.rooms;
  openRoomDialog("Merge rooms", `Combine ${roomName(a)} and ${roomName(b)} into one room on the robot.`, "Merge rooms");
  roomWrite = () => saveMapEdit(ed,
    () => doAction("merge_rooms", { revision: ed.revision, rooms: [a, b] }, { quiet: true }),
    (map) => ![a, b].every((id) => map.rooms.some((room) => room.id === id)));
  updateRoomSubmit();
}

export function splitRoom(): void {
  const ed = S.edit;
  if (!ed?.line || editBusy(ed) || !ed.rooms.length) return;
  const room = ed.rooms[0];
  const count = S.map?.rooms.length ?? 0;
  const [[x0, y0], [x1, y1]] = ed.line;
  const line = [...pxToMm(x0, y0), ...pxToMm(x1, y1)];
  openRoomDialog("Split room", `Divide ${roomName(room)} along the line shown on the map.`, "Split room");
  roomWrite = () => saveMapEdit(ed,
    () => doAction("split_room", { revision: ed.revision, room, line }, { quiet: true }),
    (map) => map.rooms.length > count);
  updateRoomSubmit();
}

document.addEventListener("keydown", (e) => {
  const ed = S.edit;
  if (!ed || editBusy(ed) || roomDialog.open || S.tab !== "home" || closest(e.target, "input, select, textarea")) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
    e.preventDefault();
    undoEdit();
    return;
  }
  if ((e.key === "Delete" || e.key === "Backspace") && ed.sel) {
    e.preventDefault();
    deleteSelected();
    return;
  }
  if (e.key === "Escape") {
    e.preventDefault();
    const firstTool = EDIT_TOOLS[ed.mode][0][0];
    if (ed.draft || ed.line) {
      ed.draft = null;
      ed.line = null;
    } else if (ed.sel) ed.sel = null;
    else if (ed.rooms.length) ed.rooms = [];
    else if (ed.tool !== firstTool) {
      setEditTool(firstTool);
      return;
    }
    refreshMapOverlays();
  }
});
