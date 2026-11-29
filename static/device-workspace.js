export const el = id => document.getElementById(id);
export function setCameraAction(button, label, icon) {
  button.title = label;
  button.querySelector(".action-label").textContent = label;
  button.querySelector("use").setAttribute("href", "/static/camera-icons.svg#i-" + icon);
}
export const devicePath = () => "/api/devices/" + encodeURIComponent(el("device").value);
export const post = (body = {}) => ({method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
export const blankVideo = () => ({stage: "untested", firstFrameMs: null, observedMs: 0, frames: 0, stopped: false, reopened: false});
export async function api(url, options) {
  const res = await fetch(url, {...options, cache: "no-store"});
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "Request failed (" + res.status + ")");
  }
  return res.json();
}

export function lastCameraTest() {
  try { return JSON.parse(sessionStorage.getItem("camera-test:" + el("device").value)) || blankVideo(); }
  catch { return blankVideo(); }
}

export function saveCameraTest(result) {
  try { sessionStorage.setItem("camera-test:" + el("device").value, JSON.stringify(result)); } catch {}
}

export function describeDevice(data) {
  return [data.model, data.firmware && "Firmware " + data.firmware,
    data.status.ok ? data.status.value.state || "Connected" : data.status.reason].filter(Boolean).join(" · ");
}
export async function initDevicePage(refresh, controls, onChange) {
  el("device").onchange = () => {
    onChange?.();
    try { localStorage.setItem("duid", el("device").value); } catch {}
    refresh(true);
  };
  el("refresh").onclick = () => refresh();

  controls();
  try {
    const devices = (await api("/api/devices")).filter(d => d.supported);
    devices.forEach(d => el("device").add(new Option(d.name, d.duid)));
    try {
      const selected = localStorage.getItem("duid");
      if (devices.some(d => d.duid === selected)) el("device").value = selected;
    } catch { /* Storage is optional. */ }
    if (devices.length) await refresh(true);
    else el("identity").textContent = "Sign in on the dashboard and select a compatible vacuum.";
  } catch { el("identity").textContent = "Sign in on the dashboard to select your vacuum."; }
}
