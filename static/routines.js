import { renderDeviceSchedules } from "./device-schedules.js";
const get = (id) => document.getElementById(id);
const weekdays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const modeLabels = {
  fan_power: "Suction",
  water_box_mode: "Water level",
  mop_mode: "Mop route",
};
let data,
  selected,
  steps,
  timers,
  dirty = false,
  busy = false,
  stepsChanged,
  timersChanged;
const devicePath = () =>
  "/api/devices/" + encodeURIComponent(get("vacuum").value) + "/workflows";
const note = (message, error = false) => {
  get("message").textContent = message;
  get("message").dataset.error = error;
};
function node(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function button(text, onClick) {
  const b = node("button", text);
  b.type = "button";
  b.onclick = onClick;
  return b;
}
function field(text, input) {
  const label = node("label", text, "form-field");
  label.append(input);
  return label;
}
function checkbox(label, checked, change) {
  const box = node("input");
  box.type = "checkbox";
  box.checked = checked;
  box.onchange = () => change(box.checked);
  const wrapper = node("label");
  wrapper.append(box, label);
  return wrapper;
}
async function api(path, options) {
  const response = await fetch(path, { ...options, cache: "no-store" });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(result.detail)
      ? result.detail.map((d) => d.msg).join(". ")
      : result.detail;
    throw new Error(
      detail || "Roborock request failed (" + response.status + ").",
    );
  }
  return result;
}
function controls() {
  get("vacuum").disabled = busy;
  get("body").disabled = busy;
  get("refresh").disabled = busy || !get("vacuum").value;
  get("new").disabled = busy || !data?.rooms.length || data.floor == null;
  get("jobs").disabled = busy;
  get("open-jobs").disabled = busy || !get("vacuum").value;
  for (const item of get("library").children)
    if (item.tagName === "BUTTON") item.disabled = busy;
}
function discard() {
  return !dirty || confirm("Discard your unsaved changes?");
}
function mark(kind) {
  dirty = true;
  if (kind === "steps") stepsChanged = true;
  if (kind === "timers") timersChanged = true;
  note("Unsaved changes.");
}
function defaultStep() {
  const step = { original: null, rooms: [], repeat: 1 };
  for (const [k, preferred] of Object.entries({
    fan_power: 102,
    water_box_mode: 202,
    mop_mode: 300,
  })) {
    const codes = Object.keys(data.modes[k] || {}).map(Number);
    step[k] = codes.includes(preferred) ? preferred : (codes[0] ?? null);
  }
  return step;
}
function openEditor(scene) {
  selected = scene;
  dirty = stepsChanged = timersChanged = false;
  get("editor").hidden = false;
  get("jobs-panel").hidden = true;
  get("open-jobs").removeAttribute("aria-current");
  get("editor-title").textContent = scene ? "Edit routine" : "New routine";
  const url = new URL(location.href);
  url.searchParams.delete("panel");
  if (scene) url.searchParams.set("routine", scene.id);
  else url.searchParams.delete("routine");
  url.hash = new URLSearchParams({vacuum:get("vacuum").value}).toString();
  history.replaceState(null, "", url);
  get("name").value = scene?.name || "";
  get("master").checked = scene?.enabled !== false;
  steps = scene ? structuredClone(scene.steps) : [defaultStep()];
  timers = scene ? structuredClone(scene.timers) : [];
  renderLibrary();
  renderSteps();
  renderTimers();
  get("save").disabled = steps === null && timers === null;
}
function renderLibrary() {
  const list = get("library");
  list.replaceChildren();
  for (const s of data.routines) {
    const item = button("", () => {
      if (discard()) {
        openEditor(s);
        note("");
        get("editor-title").focus();
      }
    });
    const content = node("span", undefined, "library-copy");
    const count = s.timers?.length;
    const schedule = count == null ? "Mobile trigger" : count === 0 ? "Manual" :
      count === 1 ? "1 schedule" : count + " schedules";
    content.append(node("strong", s.name), node("small", s.enabled === false ? "Paused · " + schedule : schedule));
    item.append(content, node("span", "Edit", "edit-label"));
    item.setAttribute("aria-label", "Edit " + s.name);
    item.setAttribute("aria-current", String(s.id === selected?.id));
    list.append(item);
  }
  if (!data.routines.length)
    list.append(
      node("p", "No routines in this account for this vacuum.", "empty"),
    );
}
function stepEditable() {
  return (
    steps !== null &&
    data.floor != null &&
    data.rooms.length > 0 &&
    steps.every(
      (step) =>
        (step.floor == null || step.floor === data.floor) &&
        step.rooms.every((id) => data.rooms.some((r) => r.segment === id)),
    )
  );
}
function settingSelect(card, label, value, choices, change) {
  const select = node("select");
  if (value == null) select.add(new Option("Device default", ""));
  else if (!(value in choices))
    select.add(new Option("Existing value (" + value + ")", value));
  for (const [code, title] of Object.entries(choices))
    select.add(new Option(String(title).replaceAll("_", " "), code));
  select.value = value ?? "";
  select.onchange = () =>
    change(select.value === "" ? null : Number(select.value));
  card.append(field(label, select));
}
function renderSteps() {
  const root = get("steps");
  root.replaceChildren();
  const editable = stepEditable();
  get("add-step").disabled = !editable;
  if (!editable) {
    root.append(
      node(
        "p",
        steps === null
          ? "Edit these cleaning steps in the Roborock app."
          : "Select this routine’s floor in Roborock and refresh to edit its rooms. You can still edit its schedule.",
      ),
    );
    return;
  }
  steps.forEach((s, i) => {
    const card = node("div", undefined, "card"),
      head = node("div", undefined, "actions"),
      actions = node("div");
    const move = (by) => {
      [steps[i], steps[i + by]] = [steps[i + by], steps[i]];
      mark("steps");
      renderSteps();
    };
    const up = button("Earlier", () => move(-1)),
      down = button("Later", () => move(1));
    up.disabled = !i;
    down.disabled = i === steps.length - 1;
    const remove = button("Remove", () => {
      steps.splice(i, 1);
      mark("steps");
      renderSteps();
    });
    remove.disabled = steps.length === 1;
    actions.append(up, down, remove);
    head.append(node("strong", "Step " + (i + 1)), actions);
    const picks = node("fieldset");
    picks.append(node("legend", "Rooms"));
    const chips = node("div", undefined, "chips");
    for (const r of data.rooms)
      chips.append(
        checkbox(r.name, s.rooms.includes(r.segment), (on) => {
          s.rooms = on
            ? [...s.rooms, r.segment]
            : s.rooms.filter((id) => id !== r.segment);
          mark("steps");
        }),
      );
    picks.append(chips);
    const row = node("div", undefined, "row");
    for (const [key, label] of Object.entries(modeLabels)) {
      const choices = data.modes[key] || {};
      if (Object.keys(choices).length || s[key] != null)
        settingSelect(row, label, s[key], choices, (v) => {
          s[key] = v;
          mark("steps");
        });
    }
    settingSelect(row, "Passes", s.repeat, { 1: "Once", 2: "Twice" }, (v) => {
      s.repeat = v;
      mark("steps");
    });
    card.append(head, picks, row);
    root.append(card);
  });
}
function renderTimers() {
  const root = get("timers");
  root.replaceChildren();
  get("add-timer").disabled = timers === null;
  if (timers === null) {
    root.append(
      node(
        "p",
        "This routine uses an advanced mobile trigger. Its schedule is preserved.",
      ),
    );
    return;
  }
  if (!timers.length)
    root.append(node("p", "Runs manually until you add a schedule.", "empty"));
  timers.forEach((t, i) => {
    const card = node("div", undefined, "card"),
      head = node("div", undefined, "actions");
    head.append(
      node("strong", "Schedule " + (i + 1)),
      button("Remove", () => {
        timers.splice(i, 1);
        mark("timers");
        renderTimers();
      }),
    );
    const row = node("div", undefined, "row");
    const time = node("input");
    time.type = "time";
    time.required = true;
    time.value = t.time;
    time.oninput = () => {
      t.time = time.value;
      mark("timers");
    };
    const zone = node("input");
    zone.required = true;
    zone.value = t.timezone;
    zone.placeholder = "America/New_York";
    zone.oninput = () => {
      t.timezone = zone.value.trim();
      mark("timers");
    };
    row.append(field("Local start time", time), field("Time zone", zone));
    const days = node("div", undefined, "chips");
    for (const day of [1, 2, 3, 4, 5, 6, 0])
      days.append(
        checkbox(weekdays[day], t.days.includes(day), (on) => {
          t.days = on ? [...t.days, day] : t.days.filter((d) => d !== day);
          mark("timers");
        }),
      );
    card.append(
      head,
      row,
      days,
      checkbox("Schedule enabled", t.enabled, (on) => {
        t.enabled = on;
        mark("timers");
      }),
    );
    root.append(card);
  });
}
async function reload(id) {
  busy = true;
  data = null;
  selected = null;
  dirty = false;
  controls();
  get("editor").hidden = true;
  get("jobs-panel").hidden = true;
  get("library").replaceChildren();
  note("Reading routines from Roborock…");
  try {
    data = await api(devicePath());
    renderLibrary();
    if (new URLSearchParams(location.search).get("panel") === "schedules") {
      await openJobs();
      return;
    }
    const active = id == null ? data.routines[0] : data.routines.find((s) => String(s.id) === String(id));
    if (active) openEditor(active);
    if (id != null && !active) {
      note("This routine is no longer available. Select a routine from the list.", true);
      return;
    }
    note(
      data.floor == null
        ? "Room information is unavailable. Existing routine schedules can still be edited."
        : "",
    );
  } catch (err) {
    note(err.message, true);
  } finally {
    busy = false;
    controls();
  }
}
async function openJobs() {
  selected = null;
  dirty = false;
  if (data) renderLibrary();
  busy = true;
  controls();
  get("jobs").replaceChildren();
  get("editor").hidden = true;
  get("jobs-panel").hidden = false;
  get("open-jobs").setAttribute("aria-current", "true");
  history.replaceState(null, "", "/routines?panel=schedules#" + new URLSearchParams({vacuum:get("vacuum").value}));
  get("jobs-title").focus();
  note("Reading device schedules from Roborock…");
  try {
    const base = "/api/devices/" + encodeURIComponent(get("vacuum").value);
    const { schedules } = await api(base + "/native");
    if (!schedules.ok) throw new Error(schedules.reason);
    renderDeviceSchedules(get("jobs"), schedules.value, async (id, body, form) => {
      if (busy) return;
      busy = true;
      controls();
      try {
        const updated = await api(base + "/schedules/" + id, {method:"POST",
          headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
        delete form.dataset.dirty;
        dirty = Boolean(get("jobs").querySelector("[data-dirty]"));
        note(dirty ? "Schedule saved. Other schedules have unsaved changes." : "Schedule saved and confirmed in Roborock.");
        return updated;
      } catch (error) {
        note(error.message, true);
      } finally {
        busy = false;
        controls();
      }
    });
    note("");
  } catch (error) {
    note(error.message, true);
  } finally {
    busy = false;
    controls();
  }
}
get("open-jobs").onclick = () => { if (discard()) void openJobs(); };
get("jobs").oninput = e => {
  e.target.closest("form").dataset.dirty = "true";
  mark("schedule");
};
get("add-step").onclick = () => {
  steps.push(defaultStep());
  mark("steps");
  renderSteps();
};
get("add-timer").onclick = () => {
  timers.push({
    original: null,
    time: "09:00",
    days: [1, 2, 3, 4, 5],
    timezone: data.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone,
    enabled: true,
  });
  mark("timers");
  renderTimers();
};
get("new").onclick = () => {
  if (discard()) {
    openEditor(null);
    note("");
    get("name").focus();
  }
};
get("name").oninput = () => mark("name");
get("master").onchange = () => mark("enabled");
get("refresh").onclick = () => {
  if (discard()) reload(selected?.id);
};
let currentDevice;
get("vacuum").onchange = () => {
  if (!discard()) {
    get("vacuum").value = currentDevice;
    return;
  }
  currentDevice = get("vacuum").value;
  try { localStorage.setItem("duid", currentDevice); } catch {}
  history.replaceState(null, "", "/routines#" + new URLSearchParams({vacuum:currentDevice}));
  reload();
};
window.addEventListener("beforeunload", (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = "";
  }
});
get("editor").onsubmit = async (e) => {
  e.preventDefault();
  if (busy) return;
  const body = {
    name: get("name").value.trim(),
    enabled: get("master").checked,
    revision: selected?.revision ?? null,
  };
  if (!selected || stepsChanged) {
    if (!stepEditable() || steps.some((s) => !s.rooms.length)) {
      note("Choose at least one room in every step.", true);
      return;
    }
    body.floor = data.floor;
    body.steps = steps.map((s) => ({
      original: s.original,
      fan_power: s.fan_power,
      water_box_mode: s.water_box_mode,
      mop_mode: s.mop_mode,
      repeat: s.repeat,
      rooms: s.rooms.map((id) => {
        const { segment, room_id } = data.rooms.find((r) => r.segment === id);
        return { segment, room_id };
      }),
    }));
  }
  if (!selected || timersChanged) {
    if (timers.some((t) => !t.days.length)) {
      note("Choose at least one day for every schedule.", true);
      return;
    }
    body.timers = timers;
  }
  busy = true;
  controls();
  note("Saving to Roborock…");
  try {
    const saved = await api(
      devicePath() + (selected ? "/" + selected.id : ""),
      {
        method: selected ? "PUT" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      },
    );
    data.routines = data.routines.filter((s) => s.id !== saved.id);
    data.routines.push(saved);
    openEditor(saved);
    note("Saved and confirmed in your Roborock account.");
  } catch (err) {
    note(err.message + " Your draft is still open.", true);
  } finally {
    busy = false;
    controls();
  }
};
(async () => {
  try {
    const devices = (await api("/api/devices")).filter((d) => d.supported);
    const select = get("vacuum");
    for (const d of devices) select.add(new Option(d.name, d.duid));
    if (!devices.length) {
      note("Sign in on the dashboard and select a compatible vacuum.");
      return;
    }
    try {
      const id = new URLSearchParams(location.hash.slice(1)).get("vacuum") || localStorage.getItem("duid");
      if (devices.some((d) => d.duid === id)) select.value = id;
    } catch {}
    currentDevice = select.value;
    try { localStorage.setItem("duid", currentDevice); } catch {}
    await reload(new URLSearchParams(location.search).get("routine"));
  } catch {
    note("Sign in on the dashboard to manage routines and schedules.");
  }
})();
