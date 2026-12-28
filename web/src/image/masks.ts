export type MaskData = { x: number; y: number; w: number; h: number; rle: number[] };

/** Packs a painted canvas into runs, row by row. Only looks inside the given frame. */
export function packCanvas(ctx: CanvasRenderingContext2D | OffscreenCanvasRenderingContext2D, x0: number, y0: number, x1: number, y1: number): MaskData | null {
  const W = ctx.canvas.width, H = ctx.canvas.height;
  x0 = Math.max(0, Math.floor(x0)); y0 = Math.max(0, Math.floor(y0)); x1 = Math.min(W, Math.ceil(x1)); y1 = Math.min(H, Math.ceil(y1));
  const w = x1 - x0, h = y1 - y0;
  if (w < 1 || h < 1) return null;
  const px = ctx.getImageData(x0, y0, w, h).data;
  let ax = w, ay = h, bx = -1, by = -1;
  for (let y = 0, i = 3; y < h; y++) for (let x = 0; x < w; x++, i += 4) if (px[i] > 127) { if (x < ax) ax = x; if (x > bx) bx = x; if (y < ay) ay = y; by = y; }
  if (bx < 0) return null;
  const rle: number[] = [];
  let run = 0, on = false;
  for (let y = ay; y <= by; y++) for (let x = ax, i = (y * w + ax) * 4 + 3; x <= bx; x++, i += 4) { if (px[i] > 127 === on) run++; else { rle.push(run); run = 1; on = !on; } }
  rle.push(run);
  return { x: x0 + ax, y: y0 + ay, w: bx - ax + 1, h: by - ay + 1, rle };
}
export function maskCanvas(d: MaskData, hex: string): HTMLCanvasElement {
  const c = document.createElement("canvas"); c.width = d.w; c.height = d.h;
  const g = c.getContext("2d")!, im = g.createImageData(d.w, d.h), v = new Uint32Array(im.data.buffer);
  const n = parseInt(hex.slice(1), 16), abgr = (0xff000000 | ((n & 255) << 16) | (n & 0xff00) | (n >> 16)) >>> 0;
  let i = 0;
  d.rle.forEach((r, k) => { if (k % 2) v.fill(abgr, i, i + r); i += r; });
  g.putImageData(im, 0, 0);
  return c;
}
const urls = new WeakMap<MaskData, Map<string, string>>();
export function maskUrl(d: MaskData, hex: string): string {
  let m = urls.get(d); if (!m) urls.set(d, (m = new Map()));
  let u = m.get(hex); if (!u) m.set(hex, (u = maskCanvas(d, hex).toDataURL()));
  return u;
}
export function maskHit(d: MaskData, x: number, y: number): boolean {
  const px = Math.floor(x) - d.x, py = Math.floor(y) - d.y;
  if (px < 0 || py < 0 || px >= d.w || py >= d.h) return false;
  let at = py * d.w + px;
  for (let k = 0; k < d.rle.length; k++) { at -= d.rle[k]; if (at < 0) return k % 2 === 1; }
  return false;
}
export const maskArea = (d: MaskData) => d.rle.reduce((s, r, i) => s + (i % 2 ? r : 0), 0);
