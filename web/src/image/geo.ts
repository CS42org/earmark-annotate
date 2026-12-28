import type { Ann, Data } from "../doc";
import { maskHit } from "./masks";

export type P = [number, number];
export const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v));
export function bounds(a: Pick<Ann, "kind" | "data">): [number, number, number, number] {
  if (a.kind === "box" || a.kind === "mask") return [a.data.x, a.data.y, a.data.w, a.data.h];
  const p = (a.data.pts as number[][] | undefined)?.filter((q) => q.length < 3 || q[2]) ?? [];
  if (!p.length) return [0, 0, 0, 0];
  const xs = p.map((q) => q[0]), ys = p.map((q) => q[1]), x = Math.min(...xs), y = Math.min(...ys);
  return [x, y, Math.max(...xs) - x, Math.max(...ys) - y];
}
const near = (p: P, a: number[], b: number[]) => { const dx = b[0] - a[0], dy = b[1] - a[1], t = clamp(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1), 0, 1); return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy); };
export const inside = (p: P, q: number[][]) => { let r = false; for (let i = 0, j = q.length - 1; i < q.length; j = i++) if (q[i][1] > p[1] !== q[j][1] > p[1] && p[0] < ((q[j][0] - q[i][0]) * (p[1] - q[i][1])) / (q[j][1] - q[i][1]) + q[i][0]) r = !r; return r; };
/** Is this image point on the shape? "slack" is a few screen pixels, in image units. */
export function hit(a: Ann, p: P, slack: number, edges: [number, number][] | null): boolean {
  const d = a.data;
  if (a.kind === "box") return p[0] >= d.x - slack && p[1] >= d.y - slack && p[0] <= d.x + d.w + slack && p[1] <= d.y + d.h + slack;
  if (a.kind === "mask") return maskHit(d, p[0], p[1]);
  if (a.kind === "poly") return inside(p, d.pts) || (d.pts as number[][]).some((q, i) => near(p, q, d.pts[(i + 1) % d.pts.length]) < slack);
  if (a.kind === "line") return (d.pts as number[][]).some((q, i) => i > 0 && near(p, d.pts[i - 1], q) < slack * 1.6);
  if (a.kind === "key") return (d.pts as number[][]).some((q) => q[2] && Math.hypot(q[0] - p[0], q[1] - p[1]) < slack * 2.2) || joints(d.pts, edges).some(([i, j]) => near(p, d.pts[i], d.pts[j]) < slack * 1.4);
  return false;
}
/** Which keypoints are joined: the project's own list, or one after another. */
export const joints = (pts: number[][], edges: [number, number][] | null): [number, number][] => (edges ?? pts.slice(1).map((_, i) => [i, i + 1] as [number, number])).filter(([a, b]) => pts[a]?.[2] && pts[b]?.[2]);
export function shift(a: Pick<Ann, "kind" | "data">, dx: number, dy: number, W: number, H: number): Data {
  const [x, y, w, h] = bounds(a);
  dx = clamp(dx, -x, W - x - w); dy = clamp(dy, -y, H - y - h);
  if (a.kind === "mask") return { ...a.data, x: Math.round(clamp(a.data.x + dx, 0, W - w)), y: Math.round(clamp(a.data.y + dy, 0, H - h)) };
  if (a.kind === "box") return { ...a.data, x: r2(x + dx), y: r2(y + dy) };
  return { ...a.data, pts: (a.data.pts as number[][]).map((q) => (q.length > 2 && !q[2] ? q : [r2(q[0] + dx), r2(q[1] + dy), ...q.slice(2)])) };
}
export const r2 = (v: number) => Math.round(v * 100) / 100;
export const size = (a: Ann) => { const [, , w, h] = bounds(a); return a.kind === "key" ? `${(a.data.pts as number[][]).filter((p) => p[2]).length} points` : a.kind === "line" ? `${a.data.pts.length} points` : `${Math.round(w)} × ${Math.round(h)}`; };
