import { useEffect, useRef, useState } from "react";
import type { Item } from "../api";
import { signedOut, url } from "../api";
import type { Curves } from "./Timeline";

export type Wave = { d: Int8Array; per: number; top: number; rate: number; seconds: number };
const get = async (path: string, params: Record<string, unknown>, signal?: AbortSignal) => { const r = await fetch(url(path, params), { headers: { "x-apm": "1" }, signal }); if (r.status === 401) signedOut.dispatchEvent(new Event("out")); if (!r.ok) throw new Error((await r.json().catch(() => null))?.detail ?? "This recording could not be read."); return r; };

export function useWave(item: Item, ch: number | null) {
  const [w, setW] = useState<Wave | null>(null), [error, setError] = useState("");
  useEffect(() => {
    const c = new AbortController(); setW(null); setError("");
    get(`/items/${item.id}/wave`, { ch, v: item.v }, c.signal).then(async (r) => { const d = new Int8Array(await r.arrayBuffer()), h = (k: string) => Number(r.headers.get("x-" + k)); if (!c.signal.aborted) setW({ d, per: h("per-second"), top: h("top"), rate: h("rate"), seconds: h("seconds") }); }).catch((e) => { if (e.name !== "AbortError") setError(e.message); });
    return () => c.abort();
  }, [item.id, item.v, ch]);
  return { wave: w, error };
}
/** Pitch and loudness over the whole recording. */
export function useCurves(item: Item, ch: number | null, on: boolean, range: string) {
  const [c, setC] = useState<Curves | null>(null);
  useEffect(() => { if (!on) return; const x = new AbortController(); setC(null); get(`/items/${item.id}/curves`, { ch, range }, x.signal).then((r) => r.json()).then((d) => { if (!x.signal.aborted) setC(d); }).catch(() => {}); return () => x.abort(); }, [item.id, item.v, ch, on, range]);
  return c;
}
export type Measured = Record<"pitch" | "low" | "high" | "loud" | "jitter" | "shimmer" | "hnr" | "voiced", number | null>;
/** Measurements of one part, asked for again while it is being dragged. */
export function useMeasured(item: Item, a: number, b: number, ch: number | undefined, range: string) {
  const [m, setM] = useState<Measured | null>(null), [error, setError] = useState(false), busy = useRef(false), next = useRef<(() => void) | null>(null);
  useEffect(() => {
    let off = false; const run = () => { busy.current = true; get(`/items/${item.id}/measure`, { a, b: Math.min(b, item.duration!), ch, range }).then((r) => r.json()).then((d) => { if (!off) { setM(d); setError(false); } }).catch(() => { if (!off) setError(true); }).finally(() => { busy.current = false; const n = next.current; next.current = null; n?.(); }); };
    if (busy.current) next.current = () => { if (!off) run(); }; else run(); return () => { off = true; };
  }, [item.id, a, b, ch, range]); // eslint-disable-line react-hooks/exhaustive-deps
  return { m, error };
}
/** Real samples, once the view is closer than the prepared wave can show. */
export function useSamples(item: Item, ch: number | null, on: boolean, a: number, b: number) {
  const [s, setS] = useState<{ x: Int16Array; start: number; rate: number; a: number; b: number; key: string } | null>(null), key = `${item.id}:${ch}`;
  const have = s && s.key === key && s.a <= a && s.b >= b;
  useEffect(() => {
    if (!on || have) return; const c = new AbortController(), pad = (b - a) * 0.6, from = Math.max(0, a - pad), to = b + pad;
    const t = setTimeout(() => get(`/items/${item.id}/samples`, { a: Math.max(from, 0.000001), b: to, ch }, c.signal).then(async (r) => setS({ x: new Int16Array(await r.arrayBuffer()), start: Number(r.headers.get("x-start")), rate: Number(r.headers.get("x-rate")), a: from, b: to, key })).catch(() => {}), 60);
    return () => { clearTimeout(t); c.abort(); };
  }, [on, have, a, b, key]); // eslint-disable-line react-hooks/exhaustive-deps
  return s && s.key === key ? s : null;
}

const TW = 512, TH = 256;
type Tile = { grey: Uint8Array; c: HTMLCanvasElement; lut: string };
/** Spectrogram pictures, fetched in blocks and coloured here, so they follow the theme. */
export function useTiles(item: Item, ch: number | null, top: number, redraw: () => void) {
  const tiles = useRef(new Map<string, Tile | "wait" | "bad">()), again = useRef(redraw), ctl = useRef(new AbortController()); again.current = redraw;
  const base = `${item.id}:${ch}:${top}`;
  useEffect(() => { tiles.current.clear(); ctl.current = new AbortController(); again.current(); const c = ctl.current; return () => c.abort(); }, [base]);
  const load = (level: number, i: number) => {
    const k = `${level}:${i}`; if (tiles.current.has(k)) return; tiles.current.set(k, "wait");
    const d = 2 ** level, map = tiles.current, sig = ctl.current.signal;
    get(`/items/${item.id}/spectrogram`, { a: Math.max(0, i * d) || "0", d, top, ch }, sig).then((r) => r.blob()).then((b) => createImageBitmap(b)).then((im) => {
      if (sig.aborted) return; const c = document.createElement("canvas"); c.width = TW; c.height = TH; const g = c.getContext("2d", { willReadFrequently: true })!; g.drawImage(im, 0, 0); const px = g.getImageData(0, 0, TW, TH).data, grey = new Uint8Array(TW * TH); for (let j = 0; j < grey.length; j++) grey[j] = px[j * 4];
      map.set(k, { grey, c, lut: "" }); if (map.size > 160) for (const [q, v] of map) { if (typeof v === "object" && q !== k) { map.delete(q); break; } } again.current();
    }).catch(() => { if (!sig.aborted) { map.set(k, "bad"); } });
  };
  /** Paints the block that covers this time, or a rougher one while it loads. */
  const draw = (g: CanvasRenderingContext2D, t0: number, t1: number, y: number, h: number, x: (t: number) => number, level: number, lut: { key: string; rgba: Uint32Array }) => {
    const d = 2 ** level, end = item.duration ?? 0;
    for (let i = Math.max(0, Math.floor(t0 / d)); i * d < Math.min(t1, end); i++) {
      load(level, i); let l = level, j = i, t = tiles.current.get(`${l}:${j}`);
      for (let up = 0; typeof t !== "object" && up < 8; up++) { l++; j = Math.floor(j / 2); t = tiles.current.get(`${l}:${j}`); }
      if (typeof t !== "object") continue;
      if (t.lut !== lut.key) { const o = t.c.getContext("2d")!, im = o.createImageData(TW, TH), v = new Uint32Array(im.data.buffer); for (let q = 0; q < v.length; q++) v[q] = lut.rgba[t.grey[q]]; o.putImageData(im, 0, 0); t.lut = lut.key; }
      const D = 2 ** l, sx = ((i * d - j * D) / D) * TW, sw = (d / D) * TW, xa = x(i * d), xb = x((i + 1) * d);
      g.drawImage(t.c, sx, 0, sw, TH, xa, y, xb - xa + 0.6, h);
    }
  };
  return draw;
}
export const levelFor = (pxPerSecond: number, seconds: number) => Math.min(Math.ceil(Math.log2(Math.max(seconds, 0.1))), Math.max(-6, Math.floor(Math.log2(TW / (pxPerSecond * 0.8)))));
const hex = (s: string) => { s = s.trim(); return [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16)); };
const cache = new Map<string, Uint32Array>();
/** From the background colour through the theme's own colours to near white. */
export function palette(theme: string) {
  let v = cache.get(theme);
  if (!v) {
    const st = getComputedStyle(document.documentElement), c = (n: string) => hex(st.getPropertyValue(n)), bg = c("--stage"), wave = c("--wave"), warm = theme === "orange" || theme === "dusk", mid = warm ? [190, 82, 24] : theme === "snowy" ? [44, 116, 176] : theme === "forest" ? [54, 124, 72] : [28, 122, 122];
    const stops: [number, number[]][] = [[0, bg], [0.28, bg.map((x, i) => x * 0.72 + mid[i] * 0.28)], [0.6, mid], [0.82, warm ? [250, 172, 92] : theme === "snowy" ? wave : [98, 217, 176]], [1, [255, 246, 214]]];
    v = new Uint32Array(256);
    for (let i = 0; i < 256; i++) { const t = i / 255, k = Math.max(1, stops.findIndex((s) => s[0] >= t)), [p, a] = stops[k - 1], [q, b] = stops[k], f = (t - p) / (q - p), m = a.map((x, j) => Math.round(x + (b[j] - x) * f)); v[i] = (0xff000000 | (m[2] << 16) | (m[1] << 8) | m[0]) >>> 0; }
    cache.set(theme, v);
  }
  return { key: theme, rgba: v };
}
export const stamp = (t: number, digits = 2) => { t = Math.max(0, t); const f = 10 ** digits, r = Math.round(t * f) / f, m = Math.floor(r / 60), h = Math.floor(m / 60); return (h ? `${h}:${String(m % 60).padStart(2, "0")}` : `${m}`) + ":" + (r - m * 60).toFixed(digits).padStart(digits ? 3 + digits : 2, "0"); };
/** Reads "1:02.5", "62.5" or "0:01:02.5". */
export const parseStamp = (s: string): number | null => { const p = s.trim().replace(",", ".").split(":"); if (!p.length || p.length > 3 || p.some((x) => !/^\d+(\.\d*)?$|^\.\d+$/.test(x.trim()))) return null; return p.reduce((a, x) => a * 60 + Number(x), 0); };
