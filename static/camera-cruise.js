import { cruiseViewport } from "./cruise-viewport.js";

const el = id => document.getElementById(id);

// The floor image, room centres and markers all use the dashboard's base-pixel frame.
export function cruisePicker(loadMap, go, stop) {
  const image = el("cruise-image"), room = el("cruise-room"), status = el("cruise-status");
  let map, mask, target, generation = 0, busy = false, traveling = false;
  const viewport = cruiseViewport(choose);
  const place = (id, point) => {
    const marker = el(id);
    marker.hidden = !point;
    if (point) {
      marker.style.left = (100 * point.x / map.width) + "%";
      marker.style.top = (100 * point.y / map.height) + "%";
    }
  };
  function render() {
    room.disabled = busy || traveling || !map;
    el("cruise-go").hidden = traveling;
    el("cruise-go").disabled = busy || !target;
    el("cruise-stop").hidden = !traveling;
    el("cruise-stop").disabled = busy;
    el("cruise-refresh").disabled = busy || traveling;
  }
  function choose(x, y) {
    if (!map || traveling || busy) return;
    x = Math.floor(x); y = Math.floor(y);
    const inside = x >= 0 && y >= 0 && x < map.width && y < map.height;
    const [rid, terrain, , alpha] = inside ? mask.getImageData(Math.floor(x / map.scale), Math.floor(y / map.scale), 1, 1).data : [];
    const valid = alpha && (rid || terrain === 3);
    target = valid ? {x, y, revision:map.edit_revision} : null;
    const selected = valid && map.rooms.find(item => item.id === rid);
    room.value = selected ? String(rid) : "";
    status.textContent = valid ? (selected?.name || "Map point") + " selected." : "Choose an open area inside the floor plan.";
    place("cruise-pin", target);
    if (target) viewport.reveal(target);
    render();
  }
  el("cruise-map").onkeydown = event => {
    const delta = {ArrowLeft:[-1,0], ArrowRight:[1,0], ArrowUp:[0,-1], ArrowDown:[0,1]}[event.key];
    if (!delta || !map || traveling || busy) return;
    event.preventDefault();
    const origin = target || map.robot || map.rooms[0] || {x:map.width/2,y:map.height/2};
    const step = map.scale * (event.shiftKey ? 5 : 1);
    choose(Math.max(0, Math.min(map.width-1, origin.x + delta[0]*step)),
           Math.max(0, Math.min(map.height-1, origin.y + delta[1]*step)));
  };
  room.onchange = () => {
    const selected = map?.rooms.find(item => String(item.id) === room.value);
    if (selected) choose(selected.x, selected.y);
    else { target = null; place("cruise-pin", null); status.textContent = ""; render(); }
  };
  function restrictions(data) {
    const canvas = el("cruise-overlay");
    canvas.width = data.width; canvas.height = data.height;
    const ctx = canvas.getContext("2d"), frame = data.frame;
    for (const zone of data.restrictions || []) {
      if (!frame || !["wall","no_go"].includes(zone.type)) continue;
      ctx.strokeStyle = "#bb402e"; ctx.fillStyle = "#d953402f"; ctx.lineWidth = Math.max(2, data.width / 160);
      ctx.beginPath();
      for (let i = 0; i < zone.mm.length; i += 2) {
        const x = (zone.mm[i]/frame.mm - frame.left)*frame.scale;
        const y = (frame.top + frame.height-1 - zone.mm[i+1]/frame.mm)*frame.scale;
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      if (zone.type === "no_go") { ctx.closePath(); ctx.fill(); }
      ctx.stroke();
    }
  }
  async function load() {
    const token = ++generation;
    target = map = mask = null; status.textContent = ""; viewport.reset();
    el("cruise-empty").hidden = false; el("cruise-empty").textContent = "Loading current floor…";
    el("cruise-map").hidden = true; room.replaceChildren(new Option("Pick on map or choose room", ""));
    place("cruise-pin", null); place("cruise-robot", null); render();
    try {
      let data = await loadMap();
      if (data.stale && token === generation) {
        await new Promise(resolve => setTimeout(resolve, 1500));
        if (token !== generation) return;
        data = await loadMap();
      }
      if (token !== generation) return;
      if (!data.available || data.stale || !data.edit_revision || !data.base || !data.mask) {
        throw new Error("A current floor map is unavailable. Reload the map to try again.");
      }
      const hit = new Image(); hit.src = data.mask; image.src = data.base;
      await Promise.all([hit.decode(), image.decode()]);
      if (token !== generation) return;
      const canvas = document.createElement("canvas"); canvas.width = hit.width; canvas.height = hit.height;
      mask = canvas.getContext("2d", {willReadFrequently:true}); mask.drawImage(hit,0,0);
      map = data;
      for (const item of map.rooms) room.add(new Option(item.name, String(item.id)));
      restrictions(map); place("cruise-robot", map.robot);
      const floor = map.maps?.find(item => item.flag === map.current_map)?.name || "Current floor";
      image.alt = floor + ". Click open floor to select a destination, or use the room selector.";
      el("cruise-floor").textContent = floor;
      el("cruise-map").hidden = false; el("cruise-empty").hidden = true;
      viewport.load(map, mask);
    } catch (error) {
      if (token === generation) el("cruise-empty").textContent = error.message || "Could not load the current floor.";
    }
    if (token === generation) render();
  }
  el("cruise-refresh").onclick = load;
  el("cruise-go").onclick = () => { if (target && !busy && !traveling) go(target); };
  el("cruise-stop").onclick = stop;
  return {
    load,
    async refreshRobot() {
      const displayed = map;
      if (!displayed) return;
      try {
        const latest = await loadMap(displayed.image);
        if (map !== displayed) return;
        const sameFloor = latest.available && !latest.stale && latest.edit_revision === displayed.edit_revision;
        place("cruise-robot", sameFloor ? latest.robot : null);
        if (sameFloor) displayed.robot = latest.robot;
      } catch { if (map === displayed) place("cruise-robot", null); }
    },
    render(locked, moving) { busy = locked; traveling = moving; render(); },
    message(value) { status.textContent = value; },
    collapse:viewport.collapse,
    close() { ++generation; viewport.close(); map = mask = target = null; image.removeAttribute("src"); },
  };
}
