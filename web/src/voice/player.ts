import { useEffect, useMemo, useRef, useState } from "react";
import type { Item } from "../api";

export type Player = ReturnType<typeof usePlayer>;
export const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];

/** Plays one recording. The playhead moves outside React, so drawing stays smooth. */
export function usePlayer(item: Item, ch: number | null) {
  const el = useMemo(() => { const a = new Audio(); a.preload = "auto"; a.preservesPitch = true; return a; }, []);
  const [playing, setPlaying] = useState(false), [speed, setSpeed] = useState(1), [gain, setGain] = useState(1), [loop, setLoop] = useState(false), [bad, setBad] = useState(false);
  const range = useRef<{ a: number; b: number } | null>(null), subs = useRef(new Set<(t: number) => void>()), looping = useRef(loop), dur = item.duration ?? 0, want = useRef<number | null>(null);
  const g = useRef<{ ctx: AudioContext; gain: GainNode; sides: GainNode[] } | null>(null), set = useRef({ gain, ch }); set.current = { gain, ch }; looping.current = loop;
  const tell = () => { const t = want.current ?? el.currentTime; subs.current.forEach((f) => f(t)); };

  useEffect(() => { el.src = `/api/items/${item.id}/sound?v=${item.v}`; el.playbackRate = el.defaultPlaybackRate = speed; range.current = null; want.current = null; setBad(false); setPlaying(false); tell(); return () => { el.pause(); }; }, [item.id, item.v]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { el.playbackRate = el.defaultPlaybackRate = speed; }, [el, speed]);
  useEffect(() => {
    let raf = 0, beat = 0;
    const step = () => {
      const r = range.current, t = el.currentTime;
      if (r && t >= r.b - 0.004 && !el.paused) { if (looping.current) el.currentTime = r.a; else { el.pause(); el.currentTime = r.a; range.current = null; } }
      if (Date.now() - beat > 20_000) { beat = Date.now(); window.dispatchEvent(new Event("apm-active")); }
      tell(); if (!el.paused) raf = requestAnimationFrame(step);
    };
    const on = () => { setPlaying(true); cancelAnimationFrame(raf); step(); }, off = () => { setPlaying(false); tell(); }, sought = () => { want.current = null; tell(); };
    const end = () => { if (looping.current) { el.currentTime = range.current?.a ?? 0; void el.play(); } else range.current = null; }, err = () => { if (el.src) setBad(true); };
    const slow = () => { if (document.hidden && !el.paused) step(); };
    const list: [string, () => void][] = [["play", on], ["pause", off], ["seeked", sought], ["loadedmetadata", sought], ["ended", end], ["error", err], ["timeupdate", slow]];
    list.forEach(([n, f]) => el.addEventListener(n, f));
    return () => { list.forEach(([n, f]) => el.removeEventListener(n, f)); cancelAnimationFrame(raf); el.pause(); void g.current?.ctx.close(); g.current = null; };
  }, [el]); // eslint-disable-line react-hooks/exhaustive-deps

  const wire = () => { // louder and one-sided listening need the browser's sound mixer
    if (!g.current && (set.current.gain !== 1 || set.current.ch !== null)) {
      const ctx = new AudioContext(), src = ctx.createMediaElementSource(el), split = ctx.createChannelSplitter(2), out = ctx.createGain(), soft = ctx.createDynamicsCompressor(), sides = [ctx.createGain(), ctx.createGain()], all = ctx.createGain();
      soft.threshold.value = -6; soft.ratio.value = 12; soft.knee.value = 6;
      src.connect(all); all.connect(out); src.connect(split); sides.forEach((s, i) => { split.connect(s, i); s.connect(out); }); out.connect(soft); soft.connect(ctx.destination);
      g.current = { ctx, gain: out, sides: [...sides, all] };
    }
    const m = g.current; if (!m) return; void m.ctx.resume(); m.gain.gain.value = set.current.gain; m.sides.forEach((s, i) => { s.gain.value = (i === 2 ? set.current.ch === null : set.current.ch === i) ? 1 : 0; });
  };
  useEffect(() => { if (!el.paused || g.current) wire(); }, [gain, ch]); // eslint-disable-line react-hooks/exhaustive-deps

  const seek = (t: number) => { t = Math.min(Math.max(0, t), dur); want.current = t; if (range.current && (t < range.current.a - 0.01 || t > range.current.b)) range.current = null; el.currentTime = t; tell(); };
  const play = (r?: { a: number; b: number } | null) => { wire(); range.current = r ?? null; const t = want.current ?? el.currentTime; if (r && (t < r.a || t >= r.b - 0.02)) seek(r.a); else if (!r && t >= dur - 0.03) seek(0); void el.play().catch((e: Error) => { if (e.name === "NotSupportedError") setBad(true); }); }; // the browser may also refuse until the first click, which is fine
  const latest = useRef({ seek, play }); latest.current = { seek, play };
  return { playing, bad, speed, setSpeed, gain, setGain, loop, setLoop, t: () => want.current ?? el.currentTime, seek, play, pause: () => el.pause(), toggle: (r?: { a: number; b: number } | null) => { if (el.paused) play(r); else el.pause(); }, on: (f: (t: number) => void) => { subs.current.add(f); f(want.current ?? el.currentTime); return () => { subs.current.delete(f); }; } };
}
