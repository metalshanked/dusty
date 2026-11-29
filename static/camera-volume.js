import { api, devicePath, el, post, setCameraAction } from "./device-workspace.js";

const slider = el("robot-volume-level"), mute = el("robot-volume-mute");
const output = el("robot-volume-value"), status = el("robot-volume-status");
const valid = value => Number.isInteger(value) && value >= 0 && value <= 100;
const devices = new Map();
let current;

function render(state) {
  if (state !== current) return;
  const {level, previous, saving, message} = state;
  slider.disabled = mute.disabled = saving || state.reading || !valid(level);
  output.textContent = valid(level) ? level + "%" : "—";
  if (valid(level)) {
    slider.value = level;
    slider.setAttribute("aria-valuetext", level + " percent");
  }
  mute.setAttribute("aria-pressed", String(level === 0));
  setCameraAction(mute, level === 0 ? "Restore robot voice to " + previous + "%" : "Mute robot voice",
    level === 0 ? "volume-off" : "volume");
  status.textContent = message || (level === 0 ? "Voice volume is zero. The remote-viewing announcement can still sound." : "");
}

async function read(state) {
  const data = await api(state.path + "/volume", {signal:AbortSignal.timeout(15000)});
  if (!valid(data.volume)) throw new Error("Voice level unavailable");
  state.level = data.volume;
  if (state.level > 0) {
    state.previous = state.level;
    try { sessionStorage.setItem("voice-level:" + state.path, String(state.level)); } catch {}
  }
}

export async function refreshVolume() {
  if (!el("device").value) return;
  const path = devicePath();
  if (!devices.has(path)) {
    let previous;
    try { previous = Number(sessionStorage.getItem("voice-level:" + path)); } catch {}
    devices.set(path, {path, previous: valid(previous) && previous > 0 ? previous : 50,
      level:null, saving:false, reading:false, message:""});
  }
  const state = current = devices.get(path);
  if (state.saving || state.reading) { render(state); return; }
  state.reading = true;
  render(state);
  try { await read(state); state.message = ""; }
  catch { state.level = null; state.message = "Voice volume unavailable. Use Refresh status to try again."; }
  finally { state.reading = false; render(state); }
}

async function save(value) {
  const state = current;
  if (!state || !valid(value) || !valid(state.level) || state.reading || state.saving || value === state.level) return;
  state.saving = true; state.message = "Updating robot volume…"; render(state);
  let sent = false;
  try {
    await api(state.path + "/action", {...post({action:"set_volume", value}), signal:AbortSignal.timeout(20000)});
    sent = true;
  } catch { /* A lost reply can still mean the vacuum applied the change. Read it back. */ }
  try {
    await read(state);
    if (state.level === value) state.message = value === 0 ? "" : "Robot confirmed " + value + "%.";
    else state.message = (sent ? "The robot reports " : "Change unconfirmed. The robot reports ") + state.level + "%.";
  } catch {
    state.level = null; state.message = "Couldn’t confirm the volume. Use Refresh status to read it again.";
  } finally { state.saving = false; render(state); }
}

slider.oninput = () => {
  output.textContent = slider.value + "%";
  slider.setAttribute("aria-valuetext", slider.value + " percent");
};
slider.onchange = () => void save(Number(slider.value));
mute.onclick = () => void save(current.level === 0 ? current.previous : 0);
