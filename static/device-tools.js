import { scheduleLabel } from "./device-schedules.js";
import { api, describeDevice, devicePath, el, initDevicePage, lastCameraTest, post } from "./device-workspace.js";
let generation = 0, state, mapResult, cameraResult, busy = false, savingRoutine = false;
function controls() {
  el("fetch").disabled = !state || busy;
  el("report").disabled = !state;
  el("create-routine").disabled = savingRoutine || state?.floor == null || !state.rooms.ok
    || !state.rooms.value.length || !el("template").options.length;
}
function list(id, result, text, action) {
  const root = el(id);
  root.replaceChildren();
  if (!result.ok || !result.value.length) {
    root.textContent = result.ok ? "None returned by Roborock." : result.reason;
    return;
  }
  for (const row of result.value) {
    const li = document.createElement("li");
    const caption = document.createElement("span");
    caption.textContent = text(row);
    li.append(caption);
    if (action) {
      const [label, run] = action(row);
      const button = document.createElement("button");
      button.textContent = label;
      button.onclick = async () => {
        button.disabled = true;
        try { await run(); } catch (err) { el("identity").textContent = err.message; }
        finally { button.disabled = false; }
      };
      const actions = document.createElement("div");
      actions.className = "list-actions";
      if (id === "routines") {
        const edit = document.createElement("a");
        edit.className = "btn-soft btn-secondary";
        edit.textContent = "Edit";
        edit.setAttribute("aria-label", "Edit " + row.name);
        edit.href = "/routines?" + new URLSearchParams({routine:row.id}) + "#" +
          new URLSearchParams({vacuum:el("device").value});
        actions.append(edit);
      }
      actions.append(button);
      li.append(actions);
    }
    root.append(li);
  }
}
async function refresh(reset = false) {
  const current = ++generation;
  state = null;
  el("routine-rooms").querySelectorAll("label").forEach(label => label.remove());
  el("template").replaceChildren();
  for (const id of ["rooms", "floors", "routines", "schedules"]) el(id).replaceChildren();
  if (reset) {
    mapResult = {stage: "untested"};
    cameraResult = lastCameraTest();
    el("report-status").replaceChildren();
    for (const id of ["motion","matches"]) { el(id).checked = false; el(id).disabled = true; }
    el("map").hidden = true; el("map").removeAttribute("src"); el("map-status").textContent = "Ready to fetch.";
    el("motion").disabled = !cameraResult.frames;
  }
  controls();
  el("identity").textContent = "Reading the selected vacuum and Roborock account…";
  const base = devicePath();
  try {
    const data = await api(base + "/native");
    if (current !== generation) return;
    state = data;
    el("identity").textContent = describeDevice(data);
    el("floors").textContent = data.floors.ok ? data.floors.value.join(", ") || "No floors returned." : data.floors.reason;
    list("rooms", data.rooms, r => r.name, r => ["Rename", async () => {
      if (data.floor == null) throw new Error("Refresh the active floor before renaming a room.");
      const name = prompt("New name in Roborock for “" + r.name + "”", r.name)?.trim();
      if (!name || name === r.name) return;
      await api(base + "/room-name", post({segment:r.segment, room_id:r.room_id, name, floor:data.floor}));
      await refresh();
    }]);
    const templates = data.routines.ok ? data.routines.value.filter(r => r.template) : [];
    el("template").replaceChildren(...templates.map(r => new Option(r.name, r.id)));
    const roomPicker = el("routine-rooms");
    roomPicker.replaceChildren(Object.assign(document.createElement("legend"), {textContent:"Rooms to clean"}));
    for (const room of data.rooms.ok ? data.rooms.value : []) {
      const label = document.createElement("label"), cb = document.createElement("input");
      cb.type = "checkbox"; cb.value = String(room.segment); label.append(cb, " " + room.name); roomPicker.append(label);
    }
    el("routine-note").textContent = templates.length ? "" : "First create a manual, one-step room routine with uniform settings in the mobile app, then refresh.";
    list("routines", data.routines, r => r.name, r => ["Run", async () => {
      if (confirm("Run “" + r.name + "” on this vacuum?")) {
        await api(base + "/action", post({action: "run_routine", id: r.id})); await refresh();
      }
    }]);
    list("schedules", data.schedules, job => scheduleLabel(job) + (job.enabled ? " · Enabled" : " · Paused"));
    el("manage-jobs").href = "/routines?panel=schedules#" + new URLSearchParams({vacuum:el("device").value});
  } catch (err) { if (current === generation) el("identity").textContent = err.message; }
  finally { controls(); }
}
el("fetch").onclick = async () => {
  const device = el("device").value;
  busy = true; controls(); el("map").hidden = true;
  el("matches").checked = false; el("matches").disabled = true;
  el("map-status").textContent = "Requesting a fresh map…"; mapResult = {stage: "requested"};
  try {
    const res = await api(devicePath() + "/fresh-map", post());
    if (device !== el("device").value) return;
    if (!res.ok) throw new Error(res.reason);
    const image = el("map");
    image.src = "data:image/png;base64," + res.value;
    await image.decode();
    if (device !== el("device").value) return;
    image.hidden = false; el("matches").disabled = false; mapResult = {stage: "decoded", fetched: res.fetched};
    el("map-status").textContent = "Fresh map received at " + new Date(res.fetched).toLocaleTimeString();
  } catch (err) {
    if (device === el("device").value) { mapResult = {stage:"failed"}; el("map-status").textContent = err.message; }
  } finally { busy = false; controls(); }
};
el("routine-mode").onchange = () => {
  const editing = el("routine-mode").value === "edit";
  el("name-label").hidden = editing; el("routine-name").required = !editing;
};
el("routine-form").onsubmit = async event => {
  event.preventDefault();
  if (!state || el("create-routine").disabled) return;
  const device = el("device").value;
  const chosen = new Set([...el("routine-rooms").querySelectorAll("input:checked")].map(c => Number(c.value)));
  if (!chosen.size) { el("routine-note").textContent = "Select at least one room."; return; }
  const rooms = state.rooms.value.filter(r => chosen.has(r.segment)).map(({segment,room_id}) => ({segment,room_id}));
  const editing = el("routine-mode").value === "edit";
  const source = state.routines.value.find(r => r.id === Number(el("template").value));
  if (!source) return;
  const name = editing ? source.name : el("routine-name").value.trim();
  if (editing && !confirm("Replace the rooms in the Roborock routine “" + name + "”?")) return;
  savingRoutine = true; controls();
  try {
    await api(devicePath() + "/routines", post({name, source:source.id, revision:source.revision, editing, floor:state.floor, rooms}));
    if (device !== el("device").value) return;
    el("routine-name").value = ""; await refresh();
    if (device === el("device").value) el("routine-note").textContent = "Confirmed in your Roborock account.";
  } catch (err) { if (device === el("device").value) el("routine-note").textContent = err.message; }
  finally { savingRoutine = false; controls(); }
};
el("clear-inbox").onclick = async () => {
  const button = el("clear-inbox"), status = el("inbox-status");
  button.disabled = true;
  status.textContent = "Checking your Roborock inbox…";
  try {
    const {count, revision} = await api("/api/inbox");
    if (!count) {
      status.textContent = "No messages to clear.";
      return;
    }
    const label = count === 1 ? "message" : "messages";
    if (!confirm(`Permanently clear ${count} ${label} from your Roborock account across all devices?`)) {
      status.textContent = `Canceled. Found ${count} ${label}.`;
      return;
    }
    status.textContent = "Clearing messages and checking Roborock’s inbox…";
    const {cleared, remaining} = await api("/api/inbox/clear", post({revision}));
    status.textContent = `Roborock confirmed ${cleared} ${label} cleared.` +
      (remaining ? ` ${remaining} new in the inbox.` : " Your mobile app may still show cached messages.");
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
el("report").onclick = async () => {
  const fields = {status:state.status.ok, room_count:state.rooms.ok ? state.rooms.value.length : null,
    map_stage:mapResult.stage, layout_matches:el("matches").checked, video_stage:cameraResult.stage,
    frames:cameraResult.frames, observed_ms:cameraResult.observedMs, first_frame_ms:cameraResult.firstFrameMs,
    motion_seen:el("motion").checked, stopped:cameraResult.stopped, reopened:cameraResult.reopened};
  let saved;
  try { saved = await api(devicePath() + "/report", post(fields)); }
  catch (err) { el("report-status").textContent = err.message; return; }
  const file = new Blob([JSON.stringify(saved,null,2)], {type:"application/json"});
  const link = document.createElement("a"); link.href = URL.createObjectURL(file); link.download = "dusty-hardware-report.json"; link.click();
  setTimeout(() => URL.revokeObjectURL(link.href),1000);
  el("report-status").textContent = "Downloaded hardware results.";
};
initDevicePage(refresh, controls);
