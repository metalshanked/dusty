import { $ } from "./dom";

const paths = {
  robot: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="9" r="2"/><path d="M7.5 15a7 7 0 0 0 9 0"/>',
  home: '<path d="m3 5 6-2 6 2 6-2v16l-6 2-6-2-6 2zM9 3v16m6-14v16"/>',
  routines: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18m-14 4h3m3 0h3m-9 3h3"/>',
  camera: '<rect x="2.5" y="6" width="13" height="12" rx="3"/><path d="m15.5 10 6-3v10l-6-3"/>',
  settings: '<path d="M4 7h7m5 0h4M4 17h2m6 0h8"/><circle cx="13.5" cy="7" r="2.5"/><circle cx="9" cy="17" r="2.5"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
  moon: '<path d="M20 15a8.5 8.5 0 0 1-11-11A9 9 0 1 0 20 15z"/>',
  contrast: '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor"/>',
};

export function navIcon(name: keyof typeof paths): string {
  return `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${paths[name]}</svg>`;
}

const links = [
  ["home", "/", "Dashboard"],
  ["routines", "/routines", "Routines"],
  ["camera", "/hardware", "Camera"],
  ["settings", "/?section=settings", "Settings"],
] as const;
const active = location.pathname === "/routines" ? "routines" : location.pathname === "/hardware" ? "camera" :
  location.pathname === "/device-tools" || location.pathname === "/compatibility" || new URLSearchParams(location.search).get("section") === "settings" ? "settings" : "home";

$(".app-bar").innerHTML = `
  <a class="app-brand" href="/"><span class="app-mark">${navIcon("robot")}</span>Dusty</a>
  <nav class="app-nav" aria-label="Main navigation">${links.map(([key, href, label]) =>
    `<a href="${href}"${key === active ? ' aria-current="page"' : ""}>${navIcon(key)}<span>${label}</span></a>`).join("")}</nav>
  <button class="theme-btn" id="theme-btn" type="button" aria-label="Theme"></button>`;
