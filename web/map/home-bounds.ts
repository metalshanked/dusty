import type { Mask, Point } from "../types";

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

const SPECK = 40; // Ignore isolated returns smaller than 0.1 m².

export function findHome(mask: Mask, scale: number, extra: Point[]): Box {
  const { w, h, data } = mask;
  const seen = new Uint8Array(w * h);
  const queue = new Int32Array(w * h);
  const islands: { n: number; x0: number; y0: number; x1: number; y1: number }[] = [];
  // Flood-fill each connected patch of mapped blocks (diagonals count, so slanted walls hold together).
  for (let start = 0; start < w * h; start++) {
    if (seen[start] || !data[start * 4 + 3]) continue;
    const isl = { n: 0, x0: w, y0: h, x1: 0, y1: 0 };
    let head = 0;
    let tail = 0;
    queue[tail++] = start;
    seen[start] = 1;
    while (head < tail) {
      const i = queue[head++];
      const x = i % w;
      const y = (i - x) / w;
      isl.n++;
      isl.x0 = Math.min(isl.x0, x);
      isl.x1 = Math.max(isl.x1, x);
      isl.y0 = Math.min(isl.y0, y);
      isl.y1 = Math.max(isl.y1, y);
      for (let ny = Math.max(0, y - 1); ny <= Math.min(h - 1, y + 1); ny++) {
        for (let nx = Math.max(0, x - 1); nx <= Math.min(w - 1, x + 1); nx++) {
          const j = ny * w + nx;
          if (!seen[j] && data[j * 4 + 3]) {
            seen[j] = 1;
            queue[tail++] = j;
          }
        }
      }
    }
    islands.push(isl);
  }
  if (!islands.length) return { x: 0, y: 0, w: w * scale, h: h * scale };
  // Keep everything but specks (and always the biggest piece, for a map that's just begun).
  const keep = Math.min(SPECK, Math.max(...islands.map((i) => i.n)));
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const i of islands) {
    if (i.n < keep) continue;
    x0 = Math.min(x0, i.x0 * scale);
    y0 = Math.min(y0, i.y0 * scale);
    x1 = Math.max(x1, (i.x1 + 1) * scale);
    y1 = Math.max(y1, (i.y1 + 1) * scale);
  }
  // The dock and the robot always count, with room for their markers.
  const r = 4 * scale;
  for (const p of extra) {
    x0 = Math.min(x0, p.x - r);
    y0 = Math.min(y0, p.y - r);
    x1 = Math.max(x1, p.x + r);
    y1 = Math.max(y1, p.y + r);
  }
  x0 = Math.max(0, x0);
  y0 = Math.max(0, y0);
  return { x: x0, y: y0, w: Math.min(w * scale, x1) - x0, h: Math.min(h * scale, y1) - y0 };
}

