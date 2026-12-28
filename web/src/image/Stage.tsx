import { memo, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as PE, ReactNode, Ref } from "react";
import { api, ink, words } from "../api";
import type { Item, Label, Project } from "../api";
import { make } from "../doc";
import type { Ann, Data, Note } from "../doc";
import { typing } from "../lib";
import { bounds, clamp, hit, joints, r2, shift } from "./geo";
import type { P } from "./geo";
import { maskCanvas, maskUrl, packCanvas } from "./masks";

export type View = { k: number; x: number; y: number };
export type Brush = { size: number; erase: boolean };
export type StageRef = { zoom: (f: number) => void; fit: () => void; finish: () => boolean; cancel: () => boolean; back: () => boolean; skip: () => void; scale: () => number; focus: (uid: string) => void };
type Props = {
  item: Item; src: string; anns: Ann[]; labels: Label[]; project: Project; sel?: string[]; setSel?: (s: string[]) => void; commit?: (a: Ann[], together?: string) => void;
  tool?: string; label?: number | null; brush?: Brush; hidden?: boolean; notes?: Note[]; activeNote?: number | null; onPin?: (p: P) => void; onNote?: (n: Note) => void; onView?: (k: number) => void; onDraft?: (n: number) => void; onSmart?: (p: P, how: "new" | "plus" | "minus") => void; busyAt?: P | null;
  ghosts?: { ann: Ann; color?: string; dim?: boolean }[]; children?: (to: (p: P) => P) => ReactNode; ref?: Ref<StageRef>;
};
type Drag = { kind: "pan"; at: P; from: View } | { kind: "box"; a: P; b: P } | { kind: "move"; at: P; from: Ann[]; moved: boolean; clicked: string } | { kind: "size"; uid: string; h: number; from: Ann } | { kind: "pt"; uid: string; i: number; insert: boolean; from: Ann } | { kind: "paint"; last: P; box: [number, number, number, number] };
const GREY = "#7A8594";

/** One shape, drawn in screen pixels so lines and handles stay sharp at any zoom. */
const Shape = memo(function Shape({ a, color, v, on, ghost, edges, joint }: { a: Ann; color: string; v: View; on: boolean; ghost?: boolean; edges: [number, number][] | null; joint?: string[] }) {
  const X = (x: number) => x * v.k + v.x, Y = (y: number) => y * v.k + v.y, d = a.data, w = on ? 3.5 : 2.5, dash = ghost ? "9 7" : undefined;
  const pts = (p: number[][]) => p.map((q) => `${X(q[0])},${Y(q[1])}`).join(" ");
  if (a.kind === "box") return <rect x={X(d.x)} y={Y(d.y)} width={d.w * v.k} height={d.h * v.k} rx="2" fill={color} fillOpacity={on ? 0.2 : 0.12} stroke={color} strokeWidth={w} strokeDasharray={dash} />;
  if (a.kind === "poly") return <polygon points={pts(d.pts)} fill={color} fillOpacity={on ? 0.28 : 0.18} stroke={color} strokeWidth={w} strokeLinejoin="round" strokeDasharray={dash} />;
  if (a.kind === "line") return <><polyline points={pts(d.pts)} fill="none" stroke="#fff" strokeOpacity=".5" strokeWidth={w + 3} strokeLinejoin="round" strokeLinecap="round" /><polyline points={pts(d.pts)} fill="none" stroke={color} strokeWidth={w + 0.5} strokeLinejoin="round" strokeLinecap="round" strokeDasharray={dash} /></>;
  if (a.kind === "mask") return <><image href={maskUrl(d, color)} x={X(d.x)} y={Y(d.y)} width={d.w * v.k} height={d.h * v.k} preserveAspectRatio="none" opacity={on ? 0.6 : 0.45} style={{ imageRendering: v.k > 2 ? "pixelated" : "auto" }} />{(on || ghost) && <rect x={X(d.x) - 3} y={Y(d.y) - 3} width={d.w * v.k + 6} height={d.h * v.k + 6} rx="4" fill="none" stroke={color} strokeWidth="2" strokeDasharray="6 5" />}</>;
  if (a.kind === "key") return <>{joints(d.pts, edges).map(([i, j]) => <line key={`${i}-${j}`} x1={X(d.pts[i][0])} y1={Y(d.pts[i][1])} x2={X(d.pts[j][0])} y2={Y(d.pts[j][1])} stroke={color} strokeWidth={w} strokeDasharray={dash} />)}{(d.pts as number[][]).map((q, i) => q[2] ? <circle key={i} cx={X(q[0])} cy={Y(q[1])} r={on ? 7 : 5.5} fill={q[2] === 1 ? "#fff" : color} stroke={q[2] === 1 ? color : "#fff"} strokeWidth="2.500"><title>{joint?.[i] ?? `Point ${i + 1}`}{q[2] === 1 ? " (hidden)" : ""}</title></circle> : null)}</>;
  return null;
});
const HANDLES: P[] = [[0, 0], [0.5, 0], [1, 0], [1, 0.5], [1, 1], [0.5, 1], [0, 1], [0, 0.5]];
const CURSORS = ["nwse", "ns", "nesw", "ew", "nwse", "ns", "nesw", "ew"];

export function Stage(o: Props) {
  const { item, anns, labels, project, sel = [], setSel, commit, tool = "select", label = null, hidden, notes = [], onPin } = o;
  const W = item.width!, H = item.height!, edges = project.skeleton?.edges ?? null, joint = project.skeleton?.points;
  const box = useRef<HTMLDivElement>(null), paint = useRef<HTMLCanvasElement>(null), [v, setV] = useState<View | null>(null), [drag, setDragState] = useState<Drag | null>(null), [draft, setDraft] = useState<number[][]>([]), [mouse, setMouse] = useState<P | null>(null), [space, setSpace] = useState(false), [ready, setReady] = useState(""), [lost, setLost] = useState<{ src: string; why: string; n: number }>({ src: "", why: "", n: 0 });
  const dragRef = useRef<Drag | null>(null), setDrag = (d: Drag | null) => { dragRef.current = d; setDragState(d); };
  const live = useRef<Ann | null>(null), [, tick] = useState(0), fitted = useRef(true), fingers = useRef(new Map<number, P>()), pinch = useRef<{ d: number; m: P; v: View } | null>(null);
  const tap = useRef<{ at: number; p: P }>({ at: 0, p: [0, 0] });
  const [active, setActive] = useState<string | null>(null), painted = useRef<{ uid: string | null; data: Data }>({ uid: null, data: null });
  const colorOf = useCallback((id: number | null) => labels.find((l) => l.id === id)?.color ?? GREY, [labels]);
  const view = v ?? { k: 1, x: 0, y: 0 };

  // ---- view
  const fit = useCallback(() => { const r = box.current?.getBoundingClientRect(); if (!r || !r.width) return; const k = Math.min(r.width / W, r.height / H); fitted.current = true; setV({ k, x: (r.width - W * k) / 2, y: (r.height - H * k) / 2 }); }, [W, H]);
  useLayoutEffect(() => { fit(); const ro = new ResizeObserver(() => { if (fitted.current) fit(); }); ro.observe(box.current!); return () => ro.disconnect(); }, [fit]);
  const zoomAt = useCallback((f: number, at?: P) => setV((q) => { const r = box.current!.getBoundingClientRect(), p = at ?? [r.width / 2, r.height / 2], c = q ?? { k: 1, x: 0, y: 0 }, least = Math.min(r.width / W, r.height / H) * 0.5, k = clamp(c.k * f, Math.min(least, 1), 40); fitted.current = false; return { k, x: p[0] - ((p[0] - c.x) * k) / c.k, y: p[1] - ((p[1] - c.y) * k) / c.k }; }), [W, H]);
  useEffect(() => { o.onView?.(view.k); }, [view.k]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const el = box.current!, wheel = (e: WheelEvent) => { e.preventDefault(); const r = el.getBoundingClientRect(); if (e.shiftKey && !e.ctrlKey) { fitted.current = false; setV((q) => q && { ...q, x: q.x - e.deltaY - e.deltaX }); } else zoomAt(Math.exp(-clamp(e.deltaY * (e.deltaMode ? 30 : 1), -240, 240) * (e.ctrlKey ? 0.01 : 0.0016)), [e.clientX - r.left, e.clientY - r.top]); };
    el.addEventListener("wheel", wheel, { passive: false }); return () => el.removeEventListener("wheel", wheel);
  }, [zoomAt]);
  useEffect(() => {
    const d = (e: KeyboardEvent) => { if (e.key === " " && !typing(e) && !document.querySelector("dialog[open]")) { e.preventDefault(); (document.activeElement as HTMLElement | null)?.blur?.(); setSpace(true); } }, u = (e: KeyboardEvent) => { if (e.key === " ") setSpace(false); }, b = () => setSpace(false);
    window.addEventListener("keydown", d); window.addEventListener("keyup", u); window.addEventListener("blur", b); return () => { window.removeEventListener("keydown", d); window.removeEventListener("keyup", u); window.removeEventListener("blur", b); };
  }, []);

  // ---- drawing helpers
  const pos = (e: { clientX: number; clientY: number }): P => { const r = box.current!.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const img = (p: P): P => [(p[0] - view.x) / view.k, (p[1] - view.y) / view.k], inImg = (p: P): P => { const q = img(p); return [clamp(q[0], 0, W), clamp(q[1], 0, H)]; };
  const dropDraft = () => { setDraft([]); o.onDraft?.(0); };
  const putDraft = (d: number[][]) => { setDraft(d); o.onDraft?.(d.length); };
  const done = (a: Ann) => { commit?.([...anns, a]); setSel?.([a.uid]); };
  const finish = (d = draft): boolean => {
    if (tool === "poly" && d.length >= 3) done(make("poly", label, { pts: d })); else if (tool === "line" && d.length >= 2) done(make("line", label, { pts: d }));
    else if (tool === "key" && d.some((p) => p[2])) done(make("key", label, { pts: joint ? [...d, ...joint.slice(d.length).map(() => [0, 0, 0])] : d }));
    else { if (active) { setActive(null); return true; } return false; }
    dropDraft(); return true;
  };
  const joinNext = (d: number[][]) => { if (joint && d.length >= joint.length) { if (d.some((p) => p[2])) finish(d); else dropDraft(); } else putDraft(d); };
  useImperativeHandle(o.ref, () => ({ zoom: (f) => zoomAt(f), fit, scale: () => view.k, finish: () => finish(), cancel: () => { if (draft.length || dragRef.current) { dropDraft(); setDrag(null); live.current = null; return true; } if (active) { setActive(null); return true; } return false; }, back: () => { if (!draft.length) return false; putDraft(draft.slice(0, -1)); return true; }, skip: () => tool === "key" && joinNext([...draft, [0, 0, 0]]),
    focus: (uid) => { const a = anns.find((x) => x.uid === uid); if (!a) return; const [x, y, w, h] = bounds(a), r = box.current!.getBoundingClientRect(), long = Math.max(w, h), k = Math.min(r.width / (w * 1.1 || 1), r.height / (h * 1.1 || 1), Math.max(view.k, long ? Math.min(12, 80 / long) : 0)) /* all of it in view, and a tiny one large enough to see, with what is around it */, sx = x * view.k + view.x, sy = y * view.k + view.y; if (sx < -1 || sy < -1 || sx + w * view.k > r.width + 1 || sy + h * view.k > r.height + 1 || (long && long * view.k < 24)) { fitted.current = false; setV({ k, x: r.width / 2 - (x + w / 2) * k, y: r.height / 2 - (y + h / 2) * k }); } } }));
  useEffect(() => { dropDraft(); setDrag(null); if (tool !== "brush") setActive(null); }, [tool, item.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- brush: a canvas as big as the image, shown only while painting
  const target = tool === "brush" ? (anns.find((a) => a.uid === active && a.kind === "mask") ?? null) : null;
  useEffect(() => { if (tool === "brush" && sel.length === 1 && sel[0] !== active && anns.find((a) => a.uid === sel[0])?.kind === "mask") setActive(sel[0]); }, [tool, sel]); // eslint-disable-line react-hooks/exhaustive-deps
  const pcolor = target ? colorOf(target.label_id) : colorOf(label);
  useLayoutEffect(() => {
    const c = paint.current; if (!c || tool !== "brush") return;
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    if (dragRef.current?.kind === "paint") return;
    if (painted.current.uid === (target?.uid ?? null) && painted.current.data === (target?.data ?? null) && c.dataset.color === pcolor) return;
    const g = c.getContext("2d", { willReadFrequently: true })!; g.globalCompositeOperation = "source-over"; g.clearRect(0, 0, W, H);
    if (target) g.drawImage(maskCanvas(target.data, pcolor), target.data.x, target.data.y);
    painted.current = { uid: target?.uid ?? null, data: target?.data ?? null }; c.dataset.color = pcolor;
  });
  const stroke = (a: P, b: P) => { const g = paint.current!.getContext("2d", { willReadFrequently: true })!, s = o.brush!.size; g.globalCompositeOperation = o.brush!.erase ? "destination-out" : "source-over"; g.strokeStyle = g.fillStyle = pcolor; g.lineWidth = s; g.lineCap = "round"; g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke(); if (a[0] === b[0] && a[1] === b[1]) { g.beginPath(); g.arc(a[0], a[1], s / 2, 0, 7); g.fill(); } };

  // ---- pointer
  const slack = 7 / view.k;
  const under = (p: P) => { const all = anns.filter((a) => a.kind !== "tag" && hit(a, p, slack, edges)); const chosen = all.filter((a) => sel.includes(a.uid)); return (chosen.length && !all.some((a) => !sel.includes(a.uid) && area(a) < area(chosen[0]) * 0.5) ? chosen : [...all].sort((a, b) => area(a) - area(b)))[0]; };
  const one = sel.length === 1 ? anns.find((a) => a.uid === sel[0]) : undefined;
  const handleAt = (p: P): Drag | null => {
    if (!one || !commit) return null; const s = (q: number[]): P => [q[0] * view.k + view.x, q[1] * view.k + view.y], close = (q: P, r = 11) => Math.hypot(q[0] - p[0], q[1] - p[1]) < r;
    if (one.kind === "box") { const d = one.data; let best = -1, bd = 12; HANDLES.forEach(([a, b], i) => { if (i % 2 && (i % 4 === 1 ? d.w : d.h) * view.k < 44) return; const q = s([d.x + a * d.w, d.y + b * d.h]), m = Math.hypot(q[0] - p[0], q[1] - p[1]); if (m < bd) { bd = m; best = i; } }); return best < 0 ? null : { kind: "size", uid: one.uid, h: best, from: one }; }
    if (one.data.pts) { const q = one.data.pts as number[][]; for (let i = 0; i < q.length; i++) if ((q[i].length < 3 || q[i][2]) && close(s(q[i]))) return { kind: "pt", uid: one.uid, i, insert: false, from: one }; if (one.kind !== "key") for (let i = 0; i < q.length - (one.kind === "line" ? 1 : 0); i++) { const n = q[(i + 1) % q.length], m = [(q[i][0] + n[0]) / 2, (q[i][1] + n[1]) / 2]; if (Math.hypot(n[0] - q[i][0], n[1] - q[i][1]) * view.k > 34 && close(s(m), 9)) return { kind: "pt", uid: one.uid, i: i + 1, insert: true, from: { ...one, data: { ...one.data, pts: [...q.slice(0, i + 1), m, ...q.slice(i + 1)] } } }; } }
    return null;
  };
  const down = (e: PE) => {
    const p = pos(e); fingers.current.set(e.pointerId, p);
    try { box.current!.setPointerCapture(e.pointerId); } catch { /* the pointer already left */ }
    if (fingers.current.size === 2) { const [a, b] = [...fingers.current.values()]; pinch.current = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), m: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], v: view }; setDrag(null); live.current = null; return; }
    if (e.button === 1 || space || (e.button === 0 && e.altKey && tool !== "smart" && tool !== "select")) { e.preventDefault(); setDrag({ kind: "pan", at: p, from: view }); return; }
    if (e.button === 2 && tool !== "key") return;
    if (e.button > 2) return;
    const q = inImg(p), raw = img(p), out = raw[0] < 0 || raw[1] < 0 || raw[0] > W || raw[1] > H;
    if (onPin) { if (!out && e.button === 0) { onPin(q); return; } }
    if (!commit) { setDrag({ kind: "pan", at: p, from: view }); if (setSel) { const u = under(q); setSel(u ? [u.uid] : []); } return; }
    if (tool === "box") { const h = handleAt(p); if (h) return grab(h); if (!hidden) setDrag({ kind: "box", a: q, b: q }); return; }
    if (tool === "poly" || tool === "line") {
      if (tool === "poly" && draft.length >= 3 && Math.hypot(draft[0][0] * view.k + view.x - p[0], draft[0][1] * view.k + view.y - p[1]) < 12) { finish(); return; }
      const twice = e.timeStamp - tap.current.at < 400 && Math.hypot(p[0] - tap.current.p[0], p[1] - tap.current.p[1]) < 6; tap.current = { at: e.timeStamp, p };
      if (twice && draft.length >= (tool === "poly" ? 3 : 2)) { finish(); return; }
      if (!draft.length) { const h = handleAt(p); if (h) return grab(h); }
      const n = [r2(q[0]), r2(q[1])], l = draft.at(-1); if (!l || Math.hypot(l[0] - n[0], l[1] - n[1]) * view.k > 2) putDraft([...draft, n]); return;
    }
    if (tool === "key") { if (!draft.length) { const h = handleAt(p); if (h) return grab(h); } if (!out) joinNext([...draft, [r2(q[0]), r2(q[1]), e.shiftKey || e.button === 2 ? 1 : 2]]); return; }
    if (tool === "brush") { if (!target && o.brush!.erase) return; const s = o.brush!.size; stroke(raw, raw); const b = target ? bounds(target) : [raw[0], raw[1], 0, 0]; setDrag({ kind: "paint", last: raw, box: [Math.min(b[0], raw[0] - s), Math.min(b[1], raw[1] - s), Math.max(b[0] + b[2], raw[0] + s), Math.max(b[1] + b[3], raw[1] + s)] }); return; }
    if (tool === "smart") { if (!out) o.onSmart?.(q, e.altKey ? "minus" : e.shiftKey ? "plus" : "new"); return; }
    const h = handleAt(p);
    if (h && e.altKey && h.kind === "pt" && !h.insert && one && one.kind !== "key" && one.data.pts.length > (one.kind === "poly" ? 3 : 2)) { commit(anns.map((a) => (a.uid === one.uid ? { ...a, data: { ...a.data, pts: a.data.pts.filter((_: P, i: number) => i !== h.i) } } : a))); return; }
    if (h) return grab(h);
    const u = hidden ? undefined : under(q);
    if (u) { const s = e.shiftKey || e.ctrlKey || e.metaKey ? (sel.includes(u.uid) ? sel.filter((x) => x !== u.uid) : [...sel, u.uid]) : sel.includes(u.uid) ? sel : [u.uid]; setSel?.(s); if (s.includes(u.uid)) setDrag({ kind: "move", at: q, from: anns.filter((a) => s.includes(a.uid)), moved: false, clicked: u.uid }); }
    else { if (!e.shiftKey) setSel?.([]); setDrag({ kind: "pan", at: p, from: view }); }
  };
  const grab = (d: Drag) => { if (d.kind === "pt" || d.kind === "size") live.current = d.from; setDrag(d); };
  const move = (e: PE) => {
    const p = pos(e); if (fingers.current.has(e.pointerId)) fingers.current.set(e.pointerId, p);
    if (pinch.current && fingers.current.size === 2) { const [a, b] = [...fingers.current.values()], z = pinch.current, m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], k = clamp((z.v.k * Math.hypot(a[0] - b[0], a[1] - b[1])) / (z.d || 1), 0.02, 40); fitted.current = false; setV({ k, x: m[0] - ((z.m[0] - z.v.x) * k) / z.v.k, y: m[1] - ((z.m[1] - z.v.y) * k) / z.v.k }); return; }
    setMouse(p); const d = dragRef.current; if (!d) return;
    if (d.kind === "pan") { fitted.current = false; setV({ ...d.from, x: d.from.x + p[0] - d.at[0], y: d.from.y + p[1] - d.at[1] }); return; }
    const q = inImg(p);
    if (d.kind === "box") { let b = q; if (e.shiftKey) { const s = Math.min(Math.abs(q[0] - d.a[0]), Math.abs(q[1] - d.a[1])); b = [d.a[0] + Math.sign(q[0] - d.a[0]) * s, d.a[1] + Math.sign(q[1] - d.a[1]) * s]; } setDrag({ ...d, b }); }
    else if (d.kind === "paint") { const raw = img(p), s = o.brush!.size; const ev = (e.nativeEvent.getCoalescedEvents?.() ?? []).map((x) => img(pos(x))); let l = d.last; for (const x of ev.length ? ev : [raw]) { stroke(l, x); l = x; } setDrag({ ...d, last: l, box: [Math.min(d.box[0], l[0] - s, d.last[0] - s), Math.min(d.box[1], l[1] - s, d.last[1] - s), Math.max(d.box[2], l[0] + s, d.last[0] + s), Math.max(d.box[3], l[1] + s, d.last[1] + s)] }); }
    else if (d.kind === "move") { const dx = q[0] - d.at[0], dy = q[1] - d.at[1]; if (!d.moved && Math.hypot(dx, dy) * view.k < 4) return; d.moved = true; moving.current = new Map(d.from.map((a) => [a.uid, shift(a, dx, dy, W, H)])); tick((n) => n + 1); }
    else if (d.kind === "pt") { const o2 = d.from.data.pts as number[][]; live.current = { ...d.from, data: { ...d.from.data, pts: o2.map((x, i) => (i === d.i ? [r2(q[0]), r2(q[1]), ...x.slice(2)] : x)) } }; tick((n) => n + 1); }
    else if (d.kind === "size") { const { x, y, w, h } = d.from.data, [hx, hy] = HANDLES[d.h]; let x1 = x, y1 = y, x2 = x + w, y2 = y + h; if (hx === 0) x1 = q[0]; if (hx === 1) x2 = q[0]; if (hy === 0) y1 = q[1]; if (hy === 1) y2 = q[1]; live.current = { ...d.from, data: rect([x1, y1], [x2, y2]) }; tick((n) => n + 1); }
  };
  const moving = useRef<Map<string, Data> | null>(null);
  const up = (e: PE) => {
    fingers.current.delete(e.pointerId); if (pinch.current) { if (!fingers.current.size) pinch.current = null; return; }
    const d = dragRef.current; if (!d) return; setDrag(null);
    if (d.kind === "box") { const b = rect(d.a, d.b); if (b.w * view.k >= 4 && b.h * view.k >= 4) done(make("box", label, b)); else { const u = under(d.a); setSel?.(u ? [u.uid] : []); } }
    else if (d.kind === "move") { const m = moving.current; moving.current = null; if (d.moved && m) commit?.(anns.map((a) => (m.has(a.uid) ? { ...a, data: m.get(a.uid) } : a))); else if (!e.shiftKey && !e.ctrlKey && !e.metaKey && sel.length > 1) setSel?.([d.clicked]); }
    else if (d.kind === "pt" || d.kind === "size") { const l = live.current; live.current = null; const before = anns.find((a) => a.uid === d.uid); if (l && before && JSON.stringify(l.data) !== JSON.stringify(before.data) && (l.kind !== "box" || (l.data.w >= 1 && l.data.h >= 1))) commit?.(anns.map((a) => (a.uid === d.uid ? l : a))); else tick((n) => n + 1); }
    else if (d.kind === "paint") {
      const g = paint.current!.getContext("2d", { willReadFrequently: true })!, m = packCanvas(g, ...d.box);
      if (target) { if (m) { painted.current = { uid: target.uid, data: m }; commit?.(anns.map((a) => (a.uid === target.uid ? { ...a, data: m } : a))); } else { setActive(null); commit?.(anns.filter((a) => a.uid !== target.uid)); } }
      else if (m) { const a = make("mask", label, m); painted.current = { uid: a.uid, data: m }; setActive(a.uid); done(a); }
    }
  };
  useEffect(() => { // arrow keys nudge what is selected
    const f = (e: KeyboardEvent) => { if (!commit || !sel.length || !e.key.startsWith("Arrow") || typing(e) || e.ctrlKey || document.querySelector('dialog[open], [role="menu"]') || (e.target as HTMLElement).closest?.('[role="radiogroup"], [role="toolbar"]')) return; e.preventDefault(); const n = e.shiftKey ? 10 : 1, dx = e.key === "ArrowLeft" ? -n : e.key === "ArrowRight" ? n : 0, dy = e.key === "ArrowUp" ? -n : e.key === "ArrowDown" ? n : 0; commit(anns.map((a) => (sel.includes(a.uid) && a.kind !== "tag" ? { ...a, data: shift(a, dx, dy, W, H) } : a)), "nudge"); };
    window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f);
  });

  // ---- picture
  const shown = useMemo(() => [...anns].filter((a) => a.kind !== "tag").sort((a, b) => area(b) - area(a)), [anns]);
  const S = (p: number[]): P => [p[0] * view.k + view.x, p[1] * view.k + view.y];
  const swap = (a: Ann): Ann => (live.current?.uid === a.uid ? live.current : moving.current?.has(a.uid) ? { ...a, data: moving.current.get(a.uid) } : a);
  const cursor = drag?.kind === "pan" ? "grabbing" : space ? "grab" : onPin ? "copy" : !commit ? "grab" : tool === "select" ? (() => { if (!mouse || drag) return drag?.kind === "move" ? "move" : "default"; const h = handleAt(mouse); return h ? (h.kind === "size" ? CURSORS[h.h] + "-resize" : "pointer") : under(img(mouse)) && !hidden ? "move" : "default"; })() : tool === "brush" ? "none" : "crosshair";
  const act = colorOf(label), me = drag ? null : mouse, inside = me && me[0] >= view.x && me[1] >= view.y && me[0] <= view.x + W * view.k && me[1] <= view.y + H * view.k;
  const chips = shown.length <= 60 || view.k > 1;
  return (
    <div ref={box} className="stage" data-testid="stage" data-ready={ready === o.src} style={{ cursor, touchAction: "none" }} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={(e) => { fingers.current.delete(e.pointerId); pinch.current = null; setDrag(null); live.current = null; moving.current = null; painted.current = { uid: "", data: null }; tick((n) => n + 1); }} onPointerLeave={() => setMouse(null)} onContextMenu={(e) => e.preventDefault()}>
      {v && <img key={lost.n} src={o.src} alt={item.name} draggable={false} onLoad={() => { setReady(o.src); if (lost.src) setLost({ src: "", why: "", n: lost.n }); }} onError={() => { const src = o.src; api(`/items/${item.id}`, { background: true }).then(() => "The file is damaged, or it is missing from the data folder. Its labels are still saved.", words).then((why) => setLost((l) => ({ src, why, n: l.n }))); }} style={{ position: "absolute", left: 0, top: 0, width: W, height: H, maxWidth: "none", transformOrigin: "0 0", transform: `translate(${v.x}px, ${v.y}px) scale(${v.k})`, imageRendering: v.k > 4 ? "pixelated" : "auto", userSelect: "none" }} />}
      {tool === "brush" && <canvas ref={paint} width={W} height={H} style={{ position: "absolute", left: 0, top: 0, opacity: hidden ? 0 : 0.55, transformOrigin: "0 0", transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})`, pointerEvents: "none", imageRendering: view.k > 2 ? "pixelated" : "auto" }} />}
      {v && <svg width="100%" height="100%" style={{ position: "absolute", inset: 0, pointerEvents: "none" }} aria-hidden="true">
        {!hidden && shown.map((a) => (target?.uid === a.uid ? null : <Shape key={a.uid} a={swap(a)} color={colorOf(a.label_id)} v={v} on={sel.includes(a.uid)} edges={edges} joint={joint} />))}
        {!hidden && chips && shown.map((a) => { const [x, y, , h] = bounds(swap(a)), l = labels.findIndex((q) => q.id === a.label_id), c = colorOf(a.label_id), t = l < 0 ? "No label" : (l < 9 ? `${l + 1} ` : "") + labels[l].name, s = S([x, y]), w = t.length * 8.1 + 18, top = s[1] - 31 < 2 && s[1] + h * v.k + 32 < (box.current?.clientHeight ?? 0) ? s[1] + h * v.k + 6 : Math.max(3, s[1] - 31); return <g key={a.uid} opacity={sel.length && !sel.includes(a.uid) ? 0.75 : 1}><rect x={Math.max(2, s[0] - 1.5)} y={top} width={w} height="25" rx="6" fill={c} /><text x={Math.max(2, s[0] - 1.5) + w / 2} y={top + 17.5} textAnchor="middle" fontSize="14" fontWeight="600" fill={ink(c)}>{t}</text></g>; })}
        {o.ghosts?.map(({ ann, color, dim }) => <g key={ann.uid} opacity={dim ? 0.55 : 1} className="ghost"><Shape a={ann} color={color ?? colorOf(ann.label_id)} v={v} on={!dim} ghost edges={edges} /></g>)}
        {!hidden && one && commit && !["key", "mask"].includes(one.kind) && (() => { const a = swap(one), c = colorOf(a.label_id); if (a.kind === "box") return HANDLES.map(([hx, hy], i) => { if (i % 2 && (i % 4 === 1 ? a.data.w : a.data.h) * v.k < 44) return null; const s = S([a.data.x + hx * a.data.w, a.data.y + hy * a.data.h]); return i % 2 ? <rect key={i} x={s[0] - (i % 4 === 1 ? 8 : 3.5)} y={s[1] - (i % 4 === 1 ? 3.5 : 8)} width={i % 4 === 1 ? 16 : 7} height={i % 4 === 1 ? 7 : 16} rx="3.500" fill="#fff" stroke={c} strokeWidth="2" /> : <circle key={i} cx={s[0]} cy={s[1]} r="7" fill="#fff" stroke={c} strokeWidth="3" />; }); const p = a.data.pts as number[][]; return <>{!drag && p.map((q, i) => { const n = p[(i + 1) % p.length]; if (a.kind === "line" && i === p.length - 1) return null; if (Math.hypot(n[0] - q[0], n[1] - q[1]) * v.k <= 34) return null; const s = S([(q[0] + n[0]) / 2, (q[1] + n[1]) / 2]); return <circle key={"m" + i} cx={s[0]} cy={s[1]} r="4.500" fill={c} stroke="#fff" strokeWidth="1.800" opacity=".85" />; })}{p.map((q, i) => { const s = S(q); return <circle key={i} cx={s[0]} cy={s[1]} r="6.500" fill="#fff" stroke={c} strokeWidth="3" />; })}</>; })()}
        {tool === "box" && commit && inside && !onPin && <g stroke={act} strokeWidth="1.500" strokeDasharray="4 5" opacity=".7"><path d={`M${me[0]} ${view.y} V${view.y + H * view.k} M${view.x} ${me[1]} H${view.x + W * view.k}`} /></g>}
        {drag?.kind === "box" && (() => { const b = rect(drag.a, drag.b), s = S([b.x, b.y]); return <><rect x={s[0]} y={s[1]} width={b.w * v.k} height={b.h * v.k} rx="2" fill={act} fillOpacity=".16" stroke={act} strokeWidth="3" /><text x={s[0] + 6} y={s[1] + b.h * v.k + 20} fontSize="13" fontWeight="600" fill="#fff" stroke="#000" strokeWidth="3" strokeOpacity=".5" paintOrder="stroke">{Math.round(b.w)} × {Math.round(b.h)}</text></>; })()}
        {!!draft.length && tool !== "key" && (() => { const p = [...draft, ...(me ? [inImg(me)] : [])].map(S); return <><polyline points={p.map((q) => q.join(",")).join(" ") + (tool === "poly" && p.length > 2 ? " " + p[0].join(",") : "")} fill={tool === "poly" ? act : "none"} fillOpacity=".14" stroke={act} strokeWidth="3" strokeLinejoin="round" />{draft.map(S).map((q, i) => <circle key={i} cx={q[0]} cy={q[1]} r={!i && tool === "poly" && draft.length > 2 ? 9 : 5.5} fill="#fff" stroke={act} strokeWidth="3" />)}</>; })()}
        {!!draft.length && tool === "key" && <Shape a={{ uid: "d", kind: "key", label_id: label, data: { pts: draft }, text: null, source: "" }} color={act} v={v} on edges={edges} joint={joint} />}
        {tool === "brush" && mouse && commit && (() => { const r = Math.max(2, (o.brush!.size * v.k) / 2); return <><circle cx={mouse[0]} cy={mouse[1]} r={r} fill="none" stroke="#000" strokeOpacity=".55" strokeWidth="3.500" /><circle cx={mouse[0]} cy={mouse[1]} r={r} fill="none" stroke={o.brush!.erase ? "#FF8A80" : "#fff"} strokeWidth="1.800" strokeDasharray={o.brush!.erase ? "5 4" : undefined} /></>; })()}
        {o.busyAt && (() => { const s = S(o.busyAt); return <circle cx={s[0]} cy={s[1]} r="14" fill="none" stroke="#fff" strokeWidth="4" className="pulse" />; })()}
      </svg>}
      {v && notes.map((n, i) => n.x !== null && n.y !== null && !n.resolved && <button type="button" key={n.id} className="pin on" aria-label={`Comment ${i + 1}: ${n.text}`} title={n.text} style={{ left: S([n.x, n.y])[0], top: S([n.x, n.y])[1], outline: o.activeNote === n.id ? "3px solid #fff" : undefined }} onPointerDown={(e) => e.stopPropagation()} onClick={() => o.onNote?.(n)}>{i + 1}</button>)}
      {v && lost.src === o.src && <div className="empty lost" role="alert" onPointerDown={(e) => e.stopPropagation()}><h3>This image cannot be shown</h3><p>{lost.why}</p><button type="button" className="btn line" onClick={() => setLost({ src: "", why: "", n: lost.n + 1 })}>Try again</button></div>}
      {v && o.children?.(S)}
    </div>
  );
}
const rect = (a: P, b: P) => ({ x: r2(Math.min(a[0], b[0])), y: r2(Math.min(a[1], b[1])), w: r2(Math.abs(b[0] - a[0])), h: r2(Math.abs(b[1] - a[1])) });
const area = (a: Ann) => { const [, , w, h] = bounds(a); return w * h; };
