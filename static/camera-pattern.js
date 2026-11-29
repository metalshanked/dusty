// The camera SDK accepts the 3×3 gesture in row-major order.
export function cameraUnlock() {
  const byId = id => document.getElementById(id);
  const box = byId("pattern-box"), pin = byId("pin");
  const line = byId("pattern-line"), status = byId("pattern-status");
  const clear = byId("clear-pattern");
  const dots = [];
  const selected = [];
  let pointer = null, previous = null, replaceOnStart = false, drawing = false;
  let patternMode = true;
  let lastReady = false;
  const ready = () => patternMode ? selected.length >= 4 && pointer === null : /^[0-9]+$/.test(pin.value);

  function render(tip) {
    const points = selected.map(dot => dot.point);
    if (tip && selected.length) points.push(tip);
    line.setAttribute("points", points.map(p => p.join(",")).join(" "));
    clear.disabled = !selected.length;
    for (const dot of dots) dot.button.setAttribute("aria-pressed", String(selected.includes(dot)));
    const count = selected.length;
    const text = !count ? "Choose your first dot." : count + (count === 1 ? " dot selected" : " dots selected") +
      (count < 4 ? " · Add " + (4-count) + " more." : pointer !== null ? " · Lift to finish." : " · Ready to unlock.");
    if (status.textContent !== text) status.textContent = text;
    const pinText = !pin.value ? "Enter your PIN to enable unlock." : /^[0-9]+$/.test(pin.value) ? "Ready to unlock." : "Use numbers only.";
    if (byId("pin-status").textContent !== pinText) byId("pin-status").textContent = pinText;
    if (ready() !== lastReady) {
      lastReady = ready();
      byId("preview-form").dispatchEvent(new Event("unlockchange"));
    }
  }
  function reset() {
    const captured = pointer;
    pointer = previous = null;
    if (captured !== null && box.hasPointerCapture(captured)) box.releasePointerCapture(captured);
    drawing = replaceOnStart = false;
    selected.length = 0;
    pin.value = "";
    render();
  }
  function add(dot) {
    if (selected.includes(dot)) return;
    const last = selected.at(-1);
    if (last) {
      const middle = dots.find(d => d.point[0] * 2 === last.point[0] + dot.point[0] &&
        d.point[1] * 2 === last.point[1] + dot.point[1]);
      if (middle && !selected.includes(middle)) selected.push(middle);
    }
    selected.push(dot);
  }
  for (let i = 0; i < 9; i++) {
    const button = document.createElement("button");
    const row = Math.floor(i / 3), col = i % 3;
    const dot = {number:i + 1, point:[col + 0.5, row + 0.5], button};
    button.type = "button";
    button.setAttribute("aria-label", ["Top", "Middle", "Bottom"][row] + " " + ["left", "center", "right"][col] + " dot");
    button.onclick = event => {
      if (event.detail !== 0) return; // Pointer input is handled by the board.
      if (replaceOnStart) reset();
      add(dot);
      render();
    };
    box.append(button);
    dots.push(dot);
  }
  function position(event) {
    const bounds = box.getBoundingClientRect();
    return [(event.clientX - bounds.left) * 3 / bounds.width, (event.clientY - bounds.top) * 3 / bounds.height];
  }
  function track(point) {
    const [x, y] = previous;
    const dx = point[0] - x, dy = point[1] - y;
    const length2 = dx * dx + dy * dy;
    // Sample intersections along the finger's path even when move events are sparse.
    const hits = [];
    for (const dot of dots) {
      const [cx, cy] = dot.point;
      const t = length2 ? Math.max(0, Math.min(1, ((cx-x)*dx + (cy-y)*dy) / length2)) : 0;
      if (Math.hypot(cx-x-t*dx, cy-y-t*dy) <= 0.31) hits.push({dot, t});
    }
    hits.sort((a,b) => a.t-b.t);
    const before = selected.length;
    for (const hit of hits) add(hit.dot);
    if (selected.length > before) drawing = true;
    previous = point;
    render(point);
  }
  box.onpointerdown = event => {
    if (pointer !== null || event.button !== 0 || !event.isPrimary || byId("camera-auth").disabled) return;
    const point = position(event);
    const dot = dots.find(d => Math.hypot(d.point[0]-point[0], d.point[1]-point[1]) <= 0.42);
    if (!dot) return;
    if (replaceOnStart) reset();
    pointer = event.pointerId;
    previous = point;
    box.setPointerCapture(pointer);
    add(dot);
    render();
  };
  box.onpointermove = event => {
    if (event.pointerId !== pointer) return;
    const samples = event.getCoalescedEvents?.() || [];
    for (const sample of samples) track(position(sample));
    track(position(event));
  };
  box.onpointerup = event => {
    if (event.pointerId !== pointer) return;
    track(position(event));
    pointer = previous = null;
    replaceOnStart = drawing;
    drawing = false;
    render();
  };
  box.onpointercancel = box.onlostpointercapture = event => {
    if (event.pointerId === pointer) reset();
  };
  clear.onclick = reset;
  function mode(pattern) {
    if (patternMode === pattern) return;
    reset();
    patternMode = pattern;
    byId("pattern-panel").hidden = !pattern;
    byId("pin-panel").hidden = pattern;
    pin.disabled = pattern;
    pin.required = !pattern;
    for (const [id, active] of [["use-pattern", pattern], ["use-pin", !pattern]]) {
      byId(id).setAttribute("aria-pressed", String(active));
      byId(id).classList.toggle("active", active);
    }
    render();
    if (!pattern) pin.focus();
  }
  byId("use-pattern").onclick = () => mode(true);
  byId("use-pin").onclick = () => mode(false);
  pin.oninput = () => render();
  render();
  return {
    reset, ready,
    take() {
      if (patternMode && (selected.length < 4 || pointer !== null)) {
        status.textContent = "Finish a pattern with at least four dots.";
        dots[0].button.focus();
        return "";
      }
      const value = patternMode ? selected.map(dot => dot.number).join("") : pin.value;
      reset();
      return value;
    },
  };
}
