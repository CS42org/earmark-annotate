import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as PE, Ref } from "react";
import { ink } from "../api";
import type { Item, Label } from "../api";
import { make } from "../doc";
import type { Ann, Data, Note } from "../doc";
import { useApp } from "../ui";
import { levelFor, palette, stamp, useSamples, useTiles, useWave } from "./data";
import type { Player } from "./player";

export type RowId = "wave" | "freq" | "pitch" | "loud" | "who" | "words" | "sounds" | "parts" | "marks";
export type Curves = { step: number; pitch: (number | null)[]; loud: number[] };
export type LineRef = { zoom: (f: number) => void; fit: () => void; show: (a: number, b?: number) => void; cancel: () => boolean };
const NAME: Record<RowId, string> = { wave: "Wave", freq: "Frequency", pitch: "Pitch", loud: "Loudness", who: "Speaker", words: "Words", sounds: "Sounds", parts: "Parts", marks: "Markers" };
const BIG: Partial<Record<RowId, number>> = { wave: 1.1, freq: 1, pitch: 1, loud: 0.62 };
const GREY = "#7A8594", SIDE = 104, OVER = 44, RULER = 30, GAP = 10;
type Drag = { kind: "new"; a: number; b: number } | { kind: "newf"; a: number; b: number; f1: number; f2: number } | { kind: "edge"; uid: string; end: "a" | "b"; from: Ann; x: number; t: number } | { kind: "move"; uid: string; from: Ann; x: number; moved: boolean } | { kind: "box"; uid: string; from: Ann; x: number; y: number; hx: -1 | 0 | 1; hy: -1 | 0 | 1; moved: boolean } | { kind: "seek" } | { kind: "over" } | { kind: "pan"; x: number; t0: number };

type Props = {
  item: Item; anns: Ann[]; labels: Label[]; rows: RowId[]; player: Player; ch: number | null; top: number; curves?: Curves | null; sel?: string[]; setSel?: (s: string[]) => void; commit?: (a: Ann[], together?: string) => void;
  tool?: string; label?: number | null; hidden?: boolean; notes?: Note[]; activeNote?: number | null; onNote?: (n: Note) => void; tall?: RowId; ghosts?: { ann: Ann; color?: string; dim?: boolean }[]; onDrag?: (a: Ann | null) => void; ref?: Ref<LineRef>;
};

export function Timeline(o: Props) {
  const { item, anns, labels, rows, player, ch, sel = [], setSel, commit, tool = "select", label = null, hidden } = o, { theme } = useApp();
  const dur = item.duration!, box = useRef<HTMLDivElement>(null), cv = useRef<HTMLCanvasElement>(null), ov = useRef<HTMLCanvasElement>(null), head = useRef<HTMLDivElement>(null), ohead = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 }), [view, setView] = useState<{ t0: number; pps: number } | null>(null), [drag, setDragState] = useState<Drag | null>(null), [hover, setHover] = useState("default"), [, tick] = useState(0);
  const dragRef = useRef<Drag | null>(null), live = useRef<Ann | null>(null), fingers = useRef(new Map<number, [number, number]>()), pinch = useRef<{ d: number; x: number; v: { t0: number; pps: number } } | null>(null);
  const setDrag = (d: Drag | null) => { dragRef.current = d; setDragState(d); };
  const { wave, error } = useWave(item, ch);
  const fitPps = size.w / dur, v = view ?? { t0: 0, pps: fitPps }, X = (t: number) => (t - v.t0) * v.pps, T = (x: number) => v.t0 + x / v.pps, vis = size.w / (v.pps || 1);
  const most = Math.max(2000, Math.min(48000, (wave?.rate ?? 16000) / 2)), top = Math.min(o.top, (wave?.rate ?? 16000) / 2);

  useLayoutEffect(() => { const f = () => { const r = box.current?.getBoundingClientRect(); if (r) setSize({ w: Math.max(50, r.width - (r.width < 620 ? 0 : SIDE)), h: r.height }); }; f(); const ro = new ResizeObserver(f); ro.observe(box.current!); return () => ro.disconnect(); }, [!!error]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setView(null); setDrag(null); live.current = null; }, [item.id]);
  const side = size.w && box.current && box.current.clientWidth < 620 ? 0 : SIDE;
  // where each row sits
  const lay = useMemo(() => {
    const small = rows.filter((r) => !BIG[r]), thin = small.length > 2 && size.h < 560 ? 38 : 48, left = size.h - OVER - RULER - 8 - small.length * (thin + 8) - rows.filter((r) => BIG[r]).length * GAP, part = (r: RowId) => BIG[r]! * (o.tall === r ? 1.9 : 1), share = rows.reduce((s, r) => s + (BIG[r] ? part(r) : 0), 0);
    let y = OVER + 8 + RULER; return rows.map((id) => { const h = BIG[id] ? Math.max(56, (left * part(id)) / share) : thin, r = { id, y, h }; y += h + (BIG[id] ? GAP : 8); return r; });
  }, [rows, size.h, o.tall]);
  const at = (id: RowId) => lay.find((r) => r.id === id), bottom = lay.length ? lay.at(-1)!.y + lay.at(-1)!.h : 0;
  const clampView = useCallback((n: { t0: number; pps: number }) => { const pps = Math.min(most, Math.max(size.w / dur, n.pps)), w = size.w / pps; return pps <= (size.w / dur) * 1.0001 ? null : { pps, t0: Math.min(Math.max(0, n.t0), Math.max(0, dur - w)) }; }, [size.w, dur, most]);
  const zoomAt = useCallback((f: number, x?: number) => setView((q) => { const c = q ?? { t0: 0, pps: size.w / dur }, px = x ?? Math.min(size.w, Math.max(0, (player.t() - c.t0) * c.pps)), t = c.t0 + px / c.pps, pps = Math.min(most, Math.max(size.w / dur, c.pps * f)); return clampView({ pps, t0: t - px / pps }); }), [size.w, dur, most, clampView]); // eslint-disable-line react-hooks/exhaustive-deps
  const show = (a: number, b = a) => setView((q) => { const c = q ?? { t0: 0, pps: size.w / dur }, w = size.w / c.pps; if (a >= c.t0 && b <= c.t0 + w && (b - a) * c.pps > 14) return q; const pps = Math.min(c.pps, size.w / Math.max((b - a) * 1.3, 0.05)); return clampView({ pps: (b - a) * pps < 14 && b > a ? size.w / ((b - a) * 12) : pps, t0: (a + b) / 2 - size.w / pps / 2 }); });
  useImperativeHandle(o.ref, () => ({ zoom: (f) => zoomAt(f), fit: () => setView(null), show, cancel: () => { if (!dragRef.current) return false; live.current = null; setDrag(null); o.onDrag?.(null); return true; } }));
  useEffect(() => {
    const el = box.current!, wheel = (e: WheelEvent) => { e.preventDefault(); const r = el.getBoundingClientRect(), u = e.deltaMode ? 30 : 1; if ((e.shiftKey && !e.ctrlKey) || Math.abs(e.deltaX) > Math.abs(e.deltaY)) setView((q) => q && clampView({ ...q, t0: q.t0 + ((e.deltaX || e.deltaY) * u) / q.pps })); else zoomAt(Math.exp(-Math.min(240, Math.max(-240, e.deltaY * u)) * (e.ctrlKey ? 0.01 : 0.0016)), e.clientX - r.left - side); };
    el.addEventListener("wheel", wheel, { passive: false }); return () => el.removeEventListener("wheel", wheel);
  }, [zoomAt, clampView, side, !!error]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- playhead, moved without React
  const now = useRef({ v, w: size.w, side, clampView }); now.current = { v, w: size.w, side, clampView };
  useEffect(() => player.on((t) => {
    const n = now.current, x = (t - n.v.t0) * n.v.pps; if (!n.w) return;
    if (head.current) { head.current.style.transform = `translateX(${n.side + x}px)`; head.current.style.visibility = x < -1 || x > n.w + 1 ? "hidden" : ""; head.current.dataset.t = t.toFixed(3); }
    if (ohead.current) ohead.current.style.transform = `translateX(${n.side + (t / dur) * n.w}px)`;
    if (player.playing && !dragRef.current && (x > n.w * 0.94 || x < 0) && n.v.pps * dur > n.w * 1.001) setView(n.clampView({ pps: n.v.pps, t0: t - (n.w / n.v.pps) * 0.08 }));
  }), [player.playing, v.t0, v.pps, size.w, side, dur, item.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- drawing
  const redraw = useCallback(() => tick((n) => n + 1), []);
  const tiles = useTiles(item, ch, top, redraw), close = !!wave && v.pps > wave.per * 0.55, samples = useSamples(item, ch, close, v.t0, v.t0 + vis);
  const css = useMemo(() => { const s = getComputedStyle(document.documentElement), c = (n: string) => s.getPropertyValue(n).trim(); return { stage: c("--stage"), stage2: c("--stage2"), wave: c("--wave"), ac: c("--ac"), fg: c("--fg"), f3: c("--f3"), theme }; }, [theme]);
  useLayoutEffect(() => {
    const c = cv.current; if (!c || !size.w || bottom <= 0) return; const dpr = Math.min(2, devicePixelRatio || 1), W = Math.round(size.w * dpr), H = Math.round(bottom * dpr); if (c.width !== W || c.height !== H) { c.width = W; c.height = H; } const g = c.getContext("2d")!; g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, size.w, bottom);
    for (const r of lay) { g.save(); g.beginPath(); g.roundRect(0, r.y, size.w, r.h, 14); g.clip(); g.fillStyle = BIG[r.id] ? css.stage : "transparent"; g.fillRect(0, r.y, size.w, r.h);
      const mid = r.y + r.h / 2, up = (r.h / 2 - 8) * 0.96 * Math.min(4, player.gain);
      if (r.id === "wave" && wave) {
        g.fillStyle = css.wave; g.strokeStyle = css.wave;
        if (close && samples) { g.lineWidth = 1.6; g.beginPath(); const s = samples, k = Math.max(1, Math.floor(s.rate / v.pps / 3)), i0 = Math.max(0, Math.floor((v.t0 - s.start) * s.rate)), i1 = Math.min(s.x.length, Math.ceil((v.t0 + vis - s.start) * s.rate) + 1); for (let i = i0; i < i1; i += k) { const x = X(s.start + i / s.rate), y = mid - (s.x[i] / 32767 / wave.top) * up; if (i === i0) g.moveTo(x, y); else g.lineTo(x, y); } g.stroke(); }
        else { const step = v.pps > wave.per * 0.25 ? 2 : 4, bar = step / 2; const q0 = Math.floor((v.t0 * v.pps) / step); for (let q = q0; (q * step) / v.pps < v.t0 + vis; q++) { const a = Math.floor(((q * step) / v.pps) * wave.per), b = Math.max(a + 1, Math.floor((((q + 1) * step) / v.pps) * wave.per)); let lo = 0, hi = 0; for (let i = a * 2; i < b * 2 && i < wave.d.length; i += 2) { if (wave.d[i] < lo) lo = wave.d[i]; if (wave.d[i + 1] > hi) hi = wave.d[i + 1]; } if (a * 2 >= wave.d.length) break; const y1 = mid - (hi / 127) * up, y2 = mid - (lo / 127) * up; g.fillRect(q * step - v.t0 * v.pps, Math.min(y1, mid - 1), bar, Math.max(2, y2 - y1)); } }
      } else if (r.id === "freq") { g.imageSmoothingQuality = "high"; tiles(g, v.t0, v.t0 + vis, r.y, r.h, X, levelFor(v.pps * dpr, dur), palette(theme)); }
      else if ((r.id === "pitch" || r.id === "loud") && o.curves) curve(g, r, o.curves, r.id, v, vis, size.w, css);
      g.restore(); }
  });
  useLayoutEffect(() => {
    const c = ov.current; if (!c || !size.w) return; const dpr = Math.min(2, devicePixelRatio || 1); c.width = Math.round(size.w * dpr); c.height = OVER * dpr; const g = c.getContext("2d")!; g.scale(dpr, dpr); g.clearRect(0, 0, size.w, OVER); if (!wave) return;
    g.fillStyle = css.wave; g.globalAlpha = 0.62; const n = wave.d.length / 2; for (let x = 0; x < size.w; x += 4) { const a = Math.floor((x / size.w) * n), b = Math.max(a + 1, Math.floor(((x + 4) / size.w) * n)); let m = 0; for (let i = a * 2; i < b * 2 && i < wave.d.length; i++) m = Math.max(m, Math.abs(wave.d[i])); const h = Math.max(2, (m / 127) * (OVER - 10)); g.fillRect(x, OVER / 2 - h / 2, 2, h); }
  }, [wave, size.w, css]);

  // ---- pointer
  const pos = (e: { clientX: number; clientY: number }): [number, number] => { const r = box.current!.getBoundingClientRect(); return [e.clientX - r.left - side, e.clientY - r.top]; };
  const F = (y: number) => { const r = at("freq")!; return Math.min(top, Math.max(0, ((r.y + r.h - y) / r.h) * top)); }, Y = (f: number) => { const r = at("freq")!; return r.y + r.h - (Math.min(f, top) / top) * r.h; };
  const mine = (a: Ann) => a.data.ch === undefined || ch === null || a.data.ch === ch;
  const segs = useMemo(() => anns.filter((a) => a.kind === "seg" && mine(a)).sort((a, b) => a.data.a - b.data.a), [anns, ch]), freqs = useMemo(() => anns.filter((a) => a.kind === "freq" && mine(a)), [anns, ch]), flags = useMemo(() => anns.filter((a) => a.kind === "flag"), [anns]); // eslint-disable-line react-hooks/exhaustive-deps
  const rowAt = (y: number): RowId | "over" | "ruler" | null => y < OVER + 4 ? "over" : y < OVER + 8 + RULER ? "ruler" : (lay.find((r) => y >= r.y - 4 && y <= r.y + r.h + 4)?.id ?? null);
  const under = (x: number, y: number): Drag | null => {
    const row = rowAt(y); if (!row || row === "over" || row === "ruler") return null; const t = T(x), px = 7 / v.pps;
    if (row === "freq" || row === "sounds") for (const a of [...freqs].sort((p, q) => Number(sel.includes(q.uid)) - Number(sel.includes(p.uid)) || (p.data.b - p.data.a) - (q.data.b - q.data.a))) {
      const x1 = X(a.data.a), x2 = X(a.data.b); if (row === "sounds") { if (t >= a.data.a && t <= a.data.b) return { kind: "box", uid: a.uid, from: a, x, y, hx: 0, hy: 0, moved: false }; continue; }
      const y1 = Y(a.data.hi), y2 = Y(a.data.lo); if (x < x1 - 7 || x > x2 + 7 || y < y1 - 7 || y > y2 + 7) continue; const on = sel.includes(a.uid);
      return { kind: "box", uid: a.uid, from: a, x, y, hx: on && x < x1 + 7 ? -1 : on && x > x2 - 7 ? 1 : 0, hy: on && y < y1 + 7 ? 1 : on && y > y2 - 7 ? -1 : 0, moved: false };
    }
    const list = segs.filter((a) => t >= a.data.a - px && t <= a.data.b + px).sort((p, q) => Number(sel.includes(q.uid)) - Number(sel.includes(p.uid)) || (p.data.b - p.data.a) - (q.data.b - q.data.a));
    for (const a of list) { const wide = (a.data.b - a.data.a) * v.pps, near = Math.min(9, sel.includes(a.uid) ? 9 : wide / 4); if (commit && Math.abs(X(a.data.a) - x) < near) return { kind: "edge", uid: a.uid, end: "a", from: a, x, t: a.data.a }; if (commit && Math.abs(X(a.data.b) - x) < near) return { kind: "edge", uid: a.uid, end: "b", from: a, x, t: a.data.b }; }
    const a = list.find((q) => t >= q.data.a && t <= q.data.b); return a ? { kind: "move", uid: a.uid, from: a, x, moved: false } : null;
  };
  /** Pulls a time onto a nearby edge, unless Shift asks for fine steps. */
  const snap = (t: number, e: { shiftKey: boolean }, skip?: string) => { t = Math.min(dur, Math.max(0, t)); if (e.shiftKey) return t; let best = t, d = 6 / v.pps; for (const s of [0, dur, player.playing ? -1 : player.t(), ...segs.filter((q) => q.uid !== skip).flatMap((q) => [q.data.a, q.data.b])]) if (s >= 0 && Math.abs(s - t) < d) { d = Math.abs(s - t); best = s; } return best; };
  const r4 = (n: number) => Math.round(n * 1e4) / 1e4;
  const down = (e: PE) => {
    const [x, y] = pos(e); if (x < 0 && side) return; fingers.current.set(e.pointerId, [x, y]); try { box.current!.setPointerCapture(e.pointerId); } catch { /* the pointer already left */ }
    if (fingers.current.size === 2) { const [a, b] = [...fingers.current.values()]; pinch.current = { d: Math.abs(a[0] - b[0]) || 1, x: (a[0] + b[0]) / 2, v }; setDrag(null); live.current = null; return; }
    if (e.button === 1) { e.preventDefault(); setDrag({ kind: "pan", x, t0: v.t0 }); return; } if (e.button) return;
    const row = rowAt(y), t = T(x);
    if (row === "over") { setDrag({ kind: "over" }); moveOver(x); return; } if (row === "ruler" || !row) { setDrag({ kind: "seek" }); player.seek(t); return; }
    if (row === "marks") { const f = flags.find((q) => { const d = x - X(q.data.t); return d > -6 && d < 120; }); if (f) { setSel?.([f.uid]); player.seek(f.data.t); return; } }
    const u = hidden ? null : under(x, y);
    if (commit && tool === "freq" && row === "freq" && !(u?.kind === "box" && sel.includes(u.uid))) { const f = F(y); setDrag({ kind: "newf", a: t, b: t, f1: f, f2: f }); return; }
    if (u && (tool !== "seg" || u.kind === "edge" || u.kind === "box" || ("uid" in u && sel.includes(u.uid)) || !BIG[row as RowId])) { if ("uid" in u) setSel?.([u.uid]); if (commit) { if (u.kind === "edge") live.current = u.from; setDrag(u); } else if (!player.playing) player.seek(t); return; }
    if (commit && tool === "seg") { const a = snap(t, e); setDrag({ kind: "new", a, b: a }); return; }
    setSel?.([]); setDrag({ kind: "seek" }); player.seek(t);
  };
  const moveOver = (x: number) => { const t = (x / size.w) * dur; if (v.pps * dur <= size.w * 1.001) player.seek(t); else setView(clampView({ pps: v.pps, t0: t - vis / 2 })); };
  const move = (e: PE) => {
    const p = pos(e), [x, y] = p; if (fingers.current.has(e.pointerId)) fingers.current.set(e.pointerId, p);
    if (pinch.current && fingers.current.size === 2) { const [a, b] = [...fingers.current.values()], z = pinch.current, pps = z.v.pps * ((Math.abs(a[0] - b[0]) || 1) / z.d), t = z.v.t0 + z.x / z.v.pps; setView(clampView({ pps, t0: t - (a[0] + b[0]) / 2 / pps })); return; }
    const d = dragRef.current, t = T(x);
    if (!d) { const row = rowAt(y), u = hidden ? null : under(x, y); setHover(row === "over" || row === "ruler" ? "pointer" : u?.kind === "edge" ? "ew-resize" : u?.kind === "box" && (u.hx || u.hy) ? (u.hx && u.hy ? (u.hx === u.hy ? "nesw-resize" : "nwse-resize") : u.hx ? "ew-resize" : "ns-resize") : commit && tool === "seg" && BIG[row as RowId] ? "crosshair" : commit && tool === "freq" && row === "freq" ? "crosshair" : u ? "pointer" : "default"); return; }
    if (d.kind === "pan") { setView(clampView({ pps: v.pps, t0: d.t0 - (x - d.x) / v.pps })); return; } if (d.kind === "over") { moveOver(x); return; } if (d.kind === "seek") { player.seek(t); return; }
    if (d.kind === "new") { setDrag({ ...d, b: snap(t, e) }); return; } if (d.kind === "newf") { setDrag({ ...d, b: Math.min(dur, Math.max(0, t)), f2: F(y) }); return; }
    let data: Data | null = null; const fr = d.from.data;
    if (d.kind === "edge") { d.t = e.shiftKey ? d.t + (e.movementX / v.pps) * 0.1 : t; const n = snap(d.t, e, d.uid); data = d.end === "a" ? { ...fr, a: r4(Math.min(n, fr.b - 0.01)) } : { ...fr, b: r4(Math.max(n, fr.a + 0.01)) }; }
    else { if (!d.moved && Math.hypot(x - d.x, d.kind === "box" ? y - d.y : 0) < 5) return; d.moved = true; let dt = (x - d.x) / v.pps;
      if (d.kind === "move") { dt = Math.min(dur - fr.b, Math.max(-fr.a, dt)); const s = snap(fr.a + dt, e, d.uid) - fr.a, s2 = snap(fr.b + dt, e, d.uid) - fr.b; dt = Math.abs(s - dt) > 1e-9 ? s : s2; dt = Math.min(dur - fr.b, Math.max(-fr.a, dt)); data = { ...fr, a: r4(fr.a + dt), b: r4(fr.b + dt) }; }
      else { const df = at("freq") ? ((d.y - y) / at("freq")!.h) * top : 0; data = { ...fr }; if (!d.hx && !d.hy) { dt = Math.min(dur - fr.b, Math.max(-fr.a, dt)); const f = Math.min((wave?.rate ?? 0) / 2 - fr.hi, Math.max(-fr.lo, df)); data = { ...fr, a: r4(fr.a + dt), b: r4(fr.b + dt), lo: Math.round(fr.lo + f), hi: Math.round(fr.hi + f) }; } else { if (d.hx < 0) data.a = r4(Math.max(0, Math.min(fr.a + dt, fr.b - 0.01))); if (d.hx > 0) data.b = r4(Math.min(dur, Math.max(fr.b + dt, fr.a + 0.01))); if (d.hy > 0) data.hi = Math.round(Math.max(fr.hi + df, fr.lo + 10)); if (d.hy < 0) data.lo = Math.round(Math.max(0, Math.min(fr.lo + df, fr.hi - 10))); } } }
    live.current = { ...d.from, data }; o.onDrag?.(live.current); tick((n) => n + 1);
  };
  const up = (e: PE) => {
    fingers.current.delete(e.pointerId); if (pinch.current) { if (!fingers.current.size) pinch.current = null; return; } const d = dragRef.current; if (!d) return; setDrag(null); const side2 = ch === null || (item.channels ?? 1) !== 2 ? {} : { ch };
    if (d.kind === "new") { const a = Math.min(d.a, d.b), b = Math.max(d.a, d.b); if ((b - a) * v.pps >= 4) { const n = make("seg", label, { a: r4(a), b: r4(b), ...side2 }); commit!([...anns, n]); setSel?.([n.uid]); if (!player.playing) player.seek(a); } else { const u = under(X(d.a), pos(e)[1]); setSel?.(u && "uid" in u ? [u.uid] : []); player.seek(d.a); } }
    else if (d.kind === "newf") { const a = Math.min(d.a, d.b), b = Math.max(d.a, d.b), lo = Math.min(d.f1, d.f2), hi = Math.max(d.f1, d.f2); if ((b - a) * v.pps >= 4 && Math.abs(Y(lo) - Y(hi)) >= 4) { const n = make("freq", label, { a: r4(a), b: r4(b), lo: Math.round(lo), hi: Math.round(hi), ...side2 }); commit!([...anns, n]); setSel?.([n.uid]); } else player.seek(d.a); }
    else if ("uid" in d) { const l = live.current; live.current = null; o.onDrag?.(null); if (l && l.uid === d.uid && JSON.stringify(l.data) !== JSON.stringify(d.from.data)) commit?.(anns.map((q) => (q.uid === l.uid ? { ...q, data: l.data } : q))); else { tick((n) => n + 1); if ((d.kind === "move" || d.kind === "box") && !d.moved && !player.playing) player.seek(T(pos(e)[0])); } }
  };

  // ---- picture
  const colour = (id: number | null) => labels.find((l) => l.id === id)?.color ?? GREY, nameOf = (a: Ann) => labels.find((l) => l.id === a.label_id)?.name ?? (a.kind === "flag" ? a.text || "Marker" : "No label"), swap = (a: Ann) => (live.current?.uid === a.uid ? live.current : a);
  const inView = (a: Ann) => a.data.b >= v.t0 && a.data.a <= v.t0 + vis, span = (a: Ann) => { const x1 = Math.max(-20, X(a.data.a)), x2 = Math.min(size.w + 20, X(a.data.b)); return { left: x1, width: Math.max(2, x2 - x1) }; };
  const lanes = useMemo(() => { const m = new Map<string, [number, number]>(); let group: Ann[] = [], end = -1; const ends: number[] = []; const close2 = () => { group.forEach((a) => { m.set(a.uid, [m.get(a.uid)![0], ends.length]); }); group = []; ends.length = 0; }; for (const a of segs) { if (a.data.a >= end - 1e-6) { close2(); end = a.data.b; } else end = Math.max(end, a.data.b); let k = ends.findIndex((q) => q <= a.data.a + 1e-6); if (k < 0) { k = ends.length; ends.push(0); } ends[k] = a.data.b; m.set(a.uid, [k, 1]); group.push(a); } close2(); return m; }, [segs]);
  const lane = (a: Ann, h: number) => { const [k, n] = lanes.get(a.uid) ?? [0, 1]; return { top: 5 + (k * (h - 10)) / n, height: (h - 10) / n - (n > 1 ? 2 : 0) }; };
  const wr = at("wave"), upto = lay.filter((r) => BIG[r.id] && r.id !== "freq").at(-1), step = nice(vis / Math.max(2, size.w / 130)), ticks: number[] = []; for (let t = Math.ceil(v.t0 / step - 1e-6) * step; t <= v.t0 + vis + 1e-9; t += step) ticks.push(t);
  const whoRow = at("who") ?? at("parts") ?? at("sounds"), d = drag, busy = d?.kind === "new" ? [Math.min(d.a, d.b), Math.max(d.a, d.b)] : live.current && live.current.kind === "seg" ? [live.current.data.a, live.current.data.b] : null, selSeg = segs.find((a) => a.uid === sel[0]);
  if (error) return <div ref={box} className="empty" role="alert"><h3>This recording cannot be shown</h3><p>{error}</p></div>;
  return <div ref={box} className="tl" data-testid="timeline" data-ready={!!wave} data-t0={v.t0} data-pps={v.pps} style={{ cursor: d?.kind === "edge" ? "ew-resize" : d?.kind === "move" ? "grabbing" : hover, touchAction: "none" }} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={(e) => { fingers.current.delete(e.pointerId); pinch.current = null; live.current = null; setDrag(null); o.onDrag?.(null); }}>
    {!!side && <div aria-hidden="true"><span className="tl-n" style={{ top: 0, height: OVER }}>Overview</span>{lay.map((r) => <span key={r.id} className="tl-n" style={{ top: r.y, height: r.h }}>{NAME[r.id]}</span>)}</div>}
    <div className="tl-area" style={{ left: side, width: size.w }}>
      <div className="tl-over" style={{ height: OVER }}><canvas ref={ov} style={{ width: size.w, height: OVER }} />{v.pps * dur > size.w * 1.001 && <i style={{ left: (v.t0 / dur) * size.w, width: Math.max(10, (vis / dur) * size.w) }} />}</div>
      <div className="tl-ruler" style={{ top: OVER + 8, height: RULER }}>{ticks.map((t) => <span key={t.toFixed(4)} className="num" style={{ left: X(t), transform: X(t) < 20 ? "none" : X(t) > size.w - 24 ? "translateX(-100%)" : undefined }}>{stamp(t, step < 0.1 ? 2 : step < 1 ? 1 : 0)}</span>)}</div>
      {lay.filter((r) => !BIG[r.id]).map((r) => <div key={r.id} className="tl-tier" style={{ top: r.y, height: r.h }} />)}
      <canvas ref={cv} style={{ position: "absolute", left: 0, top: 0, width: size.w, height: Math.max(0, bottom) }} />
      {at("freq") && (at("freq")!.h > 150 ? [1, 0.75, 0.5, 0.25] : [1, 0.5]).map((f) => <span key={f} className="tl-hz num" style={{ top: Y(f * top) + (f === 1 ? 4 : -8) }}>{hz(f * top)}</span>)}
      {!hidden && <>
        {wr && segs.filter(inView).map((q) => { const a = swap(q), c = colour(a.label_id), on = sel.includes(a.uid), s = span(a); return <div key={a.uid} className="tl-seg" data-seg={a.uid} style={{ ...s, top: wr.y + 4, height: (on && upto ? upto.y + upto.h : wr.y + wr.h) - wr.y - 8, borderColor: c, background: `color-mix(in srgb, ${c} ${on ? 34 : 18}%, transparent)`, borderWidth: on ? 3 : 1.5 }}>{on && commit && <><i className="h a" style={{ top: Math.min(wr.h, 400) / 2 - 4 }} /><i className="h b" style={{ top: Math.min(wr.h, 400) / 2 - 4 }} /></>}</div>; })}
        {whoRow && segs.filter(inView).map((q) => { const a = swap(q), c = colour(a.label_id), s = span(a), l = lane(q, whoRow.h); return <div key={a.uid} className="tl-chip" title={nameOf(a)} style={{ left: s.left, width: s.width, top: whoRow.y + l.top, height: l.height, background: c, color: ink(c), outline: sel.includes(a.uid) ? "3px solid var(--fg)" : undefined, fontSize: l.height < 20 ? 11 : undefined }}>{s.width > 26 && <span>{nameOf(a)}</span>}</div>; })}
        {at("words") && segs.filter(inView).filter((a) => a.text).map((q) => { const a = swap(q), s = span(a), r = at("words")!, l = lane(q, r.h); return <div key={a.uid} dir="auto" className="tl-word" data-on={sel.includes(a.uid)} title={a.text!} style={{ left: s.left, width: s.width, top: r.y + l.top, height: l.height }}><span>{a.text}</span></div>; })}
        {freqs.filter(inView).map((q) => { const a = swap(q), c = colour(a.label_id), s = span(a), on = sel.includes(a.uid), r = at("sounds"); return <div key={a.uid}>{at("freq") && <div className="tl-freq" data-freq={a.uid} style={{ ...s, top: Y(a.data.hi), height: Math.max(3, Y(a.data.lo) - Y(a.data.hi)), borderColor: c, borderStyle: on ? "solid" : "dashed", background: on ? `color-mix(in srgb, ${c} 22%, transparent)` : undefined }} />}{r && <div className="tl-chip" title={nameOf(a)} style={{ left: s.left, width: s.width, top: r.y + 5, height: r.h - 10, background: c, color: ink(c), outline: on ? "3px solid var(--fg)" : undefined }}>{s.width > 26 && <span>{nameOf(a)}</span>}</div>}</div>; })}
        {flags.filter((a) => a.data.t >= v.t0 && a.data.t <= v.t0 + vis).map((a) => { const r = at("marks"), y = wr?.y ?? 0; return <div key={a.uid} className="tl-flag" data-on={sel.includes(a.uid)} style={{ left: X(a.data.t), top: y, height: (r ? r.y + r.h - 6 : bottom) - y }}>{r && <span style={{ top: r.y - y + 8 }}><svg width="20" height="16" viewBox="0 0 20 16"><path d="M0 0 H20 L15 7 L20 14 H0 Z" fill="currentColor" /></svg>{a.text || (a.label_id !== null ? nameOf(a) : "Marker")}</span>}</div>; })}
      </>}
      {o.ghosts?.map(({ ann: a, color: c, dim }) => a.kind === "seg" ? <div key={a.uid} className="tl-seg ghost" style={{ ...span(a), opacity: dim ? 0.55 : 1, top: (wr?.y ?? 0) + 4, height: (wr?.h ?? 0) - 8, borderColor: c ?? "#fff" }} /> : null)}
      {d?.kind === "new" && wr && <div className="tl-seg" style={{ left: X(Math.min(d.a, d.b)), width: Math.abs(d.b - d.a) * v.pps, top: wr.y + 4, height: wr.h - 8, borderColor: colour(label), borderWidth: 3, background: `color-mix(in srgb, ${colour(label)} 34%, transparent)` }} />}
      {d?.kind === "newf" && <div className="tl-freq" style={{ left: X(Math.min(d.a, d.b)), width: Math.abs(d.b - d.a) * v.pps, top: Y(Math.max(d.f1, d.f2)), height: Math.abs(Y(d.f1) - Y(d.f2)), borderColor: colour(label), background: `color-mix(in srgb, ${colour(label)} 22%, transparent)` }}><b className="tl-tip num" style={{ top: -30, left: 0 }}>{hz(Math.min(d.f1, d.f2))} to {hz(Math.max(d.f1, d.f2))}</b></div>}
      {busy && wr && <b className="tl-tip num" style={{ left: Math.min(size.w - 200, Math.max(0, X(busy[0]))), top: wr.y + 12 }}>{stamp(busy[0])} to {stamp(busy[1])}, {(busy[1] - busy[0]).toFixed(2)} s</b>}
      {o.notes?.map((n, i) => n.t !== null && !n.resolved && n.t >= v.t0 && n.t <= v.t0 + vis && <button type="button" key={n.id} className="pin on" aria-label={`Comment ${i + 1}: ${n.text}`} title={n.text} style={{ left: X(n.t), top: OVER + 8 + RULER, outline: o.activeNote === n.id ? "3px solid #fff" : undefined }} onPointerDown={(e) => e.stopPropagation()} onClick={() => { player.seek(n.t!); o.onNote?.(n); }}>{i + 1}</button>)}
      {selSeg && !inView(selSeg) && <button type="button" className="btn sm tl-back" onPointerDown={(e) => e.stopPropagation()} onClick={() => show(selSeg.data.a, selSeg.data.b)}>Go to the chosen segment</button>}
    </div>
    <div ref={ohead} className="tl-ohead" style={{ height: OVER }} /><div ref={head} className="tl-head" style={{ top: OVER + 8, height: Math.max(0, bottom - OVER - 8) }}><i /></div>
    {!wave && <div className="veil" style={{ display: "grid", placeItems: "center" }}><span className="f3">Preparing the recording…</span></div>}
  </div>;
}
const LINE: Record<string, string> = { orange: "#FF9A4D", snowy: "#74B7F5" }; // light themes still draw on a dark stage
const nice = (s: number) => { const p = 10 ** Math.floor(Math.log10(s)), all = s >= 60 ? [60, 120, 300, 600, 900, 1800, 3600] : s >= 10 ? [10, 15, 20, 30, 60] : [1, 2, 5, 10].map((k) => k * p); return all.find((x) => x >= s * 0.999) ?? all.at(-1)!; };
export const hz = (f: number) => (f >= 1000 ? `${Number((f / 1000).toFixed(f % 1000 ? 1 : 0))} kHz` : `${Math.round(f)} Hz`);

function curve(g: CanvasRenderingContext2D, r: { y: number; h: number }, c: Curves, id: "pitch" | "loud", v: { t0: number; pps: number }, vis: number, W: number, css: { ac: string; f3: string; wave: string; theme: string }) {
  const i0 = Math.max(0, Math.floor(v.t0 / c.step) - 1), i1 = Math.min(c.loud.length, Math.ceil((v.t0 + vis) / c.step) + 2), X = (i: number) => ((i + 0.5) * c.step - v.t0) * v.pps, pad = 12, skip = Math.max(1, Math.floor(0.5 / (c.step * v.pps)));
  if (id === "pitch") {
    const all = c.pitch.filter((p): p is number => p !== null).sort((a, b) => a - b); if (!all.length) { g.fillStyle = css.wave; g.globalAlpha = 0.7; g.font = '500 14px "Inter Variable", sans-serif'; g.fillText("No clear pitch in this recording", 16, r.y + r.h / 2); return; }
    let lo = all[Math.floor(all.length * 0.02)], hi = all[Math.ceil((all.length - 1) * 0.98)]; const m = Math.max(12, (hi - lo) * 0.18); lo = Math.max(0, lo - m); hi += m; const Y = (p: number) => r.y + r.h - pad - ((p - lo) / (hi - lo)) * (r.h - pad * 2), st = [5, 10, 20, 30, 50, 100, 200].find((s) => (hi - lo) / s <= Math.max(1.6, r.h / 42)) ?? 500;
    g.font = '400 13px "Inter Variable", sans-serif'; g.textAlign = "right"; for (let p = Math.ceil(lo / st) * st; p < hi; p += st) { g.globalAlpha = 0.28; g.fillStyle = css.wave; g.fillRect(0, Math.round(Y(p)), W, 1); g.globalAlpha = 0.8; g.fillText(`${p} Hz`, W - 10, Y(p) - 6); } g.textAlign = "left"; g.globalAlpha = 1;
    g.strokeStyle = LINE[css.theme] ?? css.ac; g.fillStyle = g.strokeStyle; g.lineWidth = 3; g.lineJoin = g.lineCap = "round"; g.beginPath(); let on = false; for (let i = i0; i < i1; i += skip) { const p = c.pitch[i]; if (p === null) { on = false; continue; } const y = Math.min(r.y + r.h - 4, Math.max(r.y + 4, Y(p))); if (on) g.lineTo(X(i), y); else { g.moveTo(X(i), y); g.lineTo(X(i) + 0.1, y); } on = true; } g.stroke();
  } else {
    const hi = Math.max(-20, ...sample(c.loud)), lo = hi - 60, Y = (d: number) => r.y + r.h - 5 - (Math.max(0, d - lo) / 60) * (r.h - 16); g.beginPath(); g.moveTo(X(i0), r.y + r.h); for (let i = i0; i < i1; i += skip) g.lineTo(X(i), Y(c.loud[i])); g.lineTo(X(i1 - 1), r.y + r.h); g.closePath(); g.fillStyle = "#F5A524"; g.globalAlpha = 0.24; g.fill(); g.globalAlpha = 1; g.beginPath(); for (let i = i0; i < i1; i += skip) g.lineTo(X(i), Y(c.loud[i])); g.strokeStyle = "#F5A524"; g.lineWidth = 2.5; g.lineJoin = "round"; g.stroke();
  }
}
const sample = (a: number[]) => { const k = Math.max(1, Math.floor(a.length / 5000)); return a.filter((_, i) => i % k === 0); };
