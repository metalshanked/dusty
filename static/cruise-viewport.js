import { findHome } from "./dist/map/home-bounds.js";

const el = id => document.getElementById(id);
const clamp = (n, low, high) => Math.max(low, Math.min(high, n));

export function cruiseViewport(choose) {
  const view = el("cruise-map"), layer = el("cruise-layer"), labels = el("cruise-labels");
  const dialog = el("cruise-dialog"), expand = el("cruise-expand");
  const panel = el("cruise-panel"), home = el("cruise-home");
  const minus = el("cruise-minus"), plus = el("cruise-plus"), fitButton = el("cruise-fit");
  let bounds, cx, cy, zoom = 1, scale = 1, dx = 0, dy = 0;
  const pointers = new Map();
  let start, dragged = false;

  function paint() {
    const w = view.clientWidth, h = view.clientHeight;
    if (!bounds || !w || !h) return;
    const pad = 18;
    scale = Math.min((w-2*pad)/bounds.w, (h-2*pad)/bounds.h)*zoom;
    const limit = (v, pos, size, span) => {
      const half = (span/2-pad)/scale;
      return size <= half*2 ? pos+size/2 : clamp(v, pos+half, pos+size-half);
    };
    cx = limit(cx, bounds.x, bounds.w, w);
    cy = limit(cy, bounds.y, bounds.h, h);
    dx = w/2-cx*scale; dy = h/2-cy*scale;
    layer.style.transform = `translate(${dx}px,${dy}px) scale(${scale})`;
    layer.style.setProperty("--marker-scale", 1/scale);
    minus.disabled = zoom <= 1; plus.disabled = zoom >= 12; fitButton.disabled = false;

    // Keep room names legible without stacking labels for neighbouring small rooms.
    const used = [];
    for (const label of labels.children) {
      const x = Number(label.dataset.x)*scale+dx, y = Number(label.dataset.y)*scale+dy;
      const half = label.offsetWidth/2;
      const rect = {left:x-half, right:x+half, top:y-24, bottom:y-4};
      const fits = rect.left >= 2 && rect.right <= w-2 && rect.top >= 2 && rect.bottom <= h-2 &&
        !used.some(r => rect.left < r.right+4 && rect.right > r.left-4 && rect.top < r.bottom+2 && rect.bottom > r.top-2);
      label.style.visibility = fits ? "visible" : "hidden";
      if (fits) used.push(rect);
    }
  }
  function fit() {
    if (!bounds) return;
    zoom = 1; cx = bounds.x+bounds.w/2; cy = bounds.y+bounds.h/2; paint();
  }
  function zoomAt(factor, from, to = from) {
    if (!bounds) return;
    const previous = zoom;
    zoom = clamp(zoom*factor, 1, 12);
    const nextScale = scale*zoom/previous;
    cx = (from.x-dx)/scale + (view.clientWidth/2-to.x)/nextScale;
    cy = (from.y-dy)/scale + (view.clientHeight/2-to.y)/nextScale;
    paint();
  }
  const middle = () => ({x:view.clientWidth/2,y:view.clientHeight/2});
  plus.onclick = () => zoomAt(1.5, middle());
  minus.onclick = () => zoomAt(1/1.5, middle());
  fitButton.onclick = fit;
  const local = event => {
    const r = view.getBoundingClientRect();
    return {x:event.clientX-r.left,y:event.clientY-r.top};
  };
  const distance = (a,b) => Math.hypot(a.x-b.x,a.y-b.y);
  const midpoint = (a,b) => ({x:(a.x+b.x)/2,y:(a.y+b.y)/2});
  view.onwheel = event => {
    if (!bounds) return;
    event.preventDefault();
    zoomAt(Math.exp(clamp(-event.deltaY*(event.deltaMode ? .045 : .0025), -1, 1)), local(event));
  };
  view.onpointerdown = event => {
    if (!bounds || event.button !== 0) return;
    const point = local(event);
    if (!pointers.size) { start = point; dragged = false; }
    else dragged = true;
    pointers.set(event.pointerId, point);
    view.setPointerCapture(event.pointerId);
  };
  view.onpointermove = event => {
    const prev = pointers.get(event.pointerId);
    if (!prev) return;
    const next = local(event);
    const other = [...pointers].find(([id]) => id !== event.pointerId)?.[1];
    pointers.set(event.pointerId, next);
    if (other) {
      dragged = true;
      zoomAt(distance(next,other)/Math.max(1,distance(prev,other)), midpoint(prev,other), midpoint(next,other));
    } else if (dragged || distance(start,next) > 5) {
      const anchor = dragged ? prev : start;
      dragged = true;
      cx -= (next.x-anchor.x)/scale; cy -= (next.y-anchor.y)/scale; paint();
    }
    view.classList.toggle("panning", dragged);
  };
  view.onpointerup = event => {
    if (!pointers.delete(event.pointerId)) return;
    const end = local(event);
    if (!dragged && distance(start,end) <= 5) choose((end.x-dx)/scale,(end.y-dy)/scale);
    if (!pointers.size) view.classList.remove("panning");
  };
  view.onlostpointercapture = view.onpointercancel = event => {
    if (pointers.delete(event.pointerId)) dragged = true;
    if (!pointers.size) view.classList.remove("panning");
  };
  expand.onclick = () => {
    dialog.append(panel); dialog.showModal(); paint(); el("cruise-done").focus();
  };
  const collapse = () => {
    if (dialog.open) dialog.close();
    if (panel.parentNode === dialog) { home.append(panel); paint(); expand.focus({preventScroll:true}); }
  };
  dialog.onclose = collapse;
  el("cruise-done").onclick = collapse;
  const resize = new ResizeObserver(paint);
  resize.observe(view);
  return {
    load(map, mask) {
      const data = mask.getImageData(0,0,mask.canvas.width,mask.canvas.height).data;
      bounds = findHome({w:mask.canvas.width,h:mask.canvas.height,data}, map.scale, [map.robot,map.charger].filter(Boolean));
      layer.style.width = map.width+"px"; layer.style.height = map.height+"px";
      labels.replaceChildren(...[...map.rooms].sort((a,b) => (b.area||0)-(a.area||0)).map(room => {
        const label = document.createElement("span");
        label.textContent = room.name; label.dataset.x = room.x; label.dataset.y = room.y;
        label.style.left = room.x+"px"; label.style.top = room.y+"px";
        return label;
      }));
      expand.disabled = false; fit();
    },
    reveal(point) {
      if (!bounds || zoom <= 1) return;
      const x = point.x*scale+dx, y = point.y*scale+dy;
      if (x < 12 || x > view.clientWidth-12 || y < 12 || y > view.clientHeight-12) {
        cx = point.x; cy = point.y; paint();
      }
    },
    reset() {
      bounds = null; pointers.clear(); labels.replaceChildren();
      expand.disabled = minus.disabled = plus.disabled = fitButton.disabled = true;
    },
    collapse,
    close() { collapse(); resize.disconnect(); pointers.clear(); },
  };
}
