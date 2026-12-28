import { useEffect, useMemo, useRef, useState } from "react";
import { api, ink, plural } from "../api";
import type { Item, Project } from "../api";
import { make } from "../doc";
import type { Ann, Doc } from "../doc";
import { Btn, Icon, Menu, MenuItem, useApp } from "../ui";

/** Smart split: finds the silences, shows the parts between them, and adds them when the person agrees. */
export function SplitPanel({ item, ch, segs, thing, project, label, pick, onParts, add, close }: { item: Item; ch: number | null; segs: Ann[]; thing: string; project: Project; label: number | null; pick: (id: number) => void; onParts: (p: Ann[]) => void; add: (p: Ann[]) => void; close: () => void }) {
  const { fail } = useApp(), [gap, setGap] = useState(0.35), [quiet, setQuiet] = useState(50), [found, setFound] = useState<{ a: number; b: number }[] | null>(null);
  useEffect(() => {
    const c = new AbortController(), t = setTimeout(() => { api<{ parts: { a: number; b: number }[] }>(`/items/${item.id}/smart-split`, { body: { ch, gap, quiet: quiet / 100 }, signal: c.signal }).then((r) => setFound(r.parts)).catch((e) => { if (!c.signal.aborted) { setFound([]); fail(e); } }); }, 160);
    return () => { clearTimeout(t); c.abort(); };
  }, [item.id, ch, gap, quiet]); // eslint-disable-line react-hooks/exhaustive-deps
  const parts = useMemo(() => (found ?? []).filter((p) => !segs.some((s) => (s.data.ch === undefined || ch === null || s.data.ch === ch) && Math.min(s.data.b, p.b) - Math.max(s.data.a, p.a) > 0.3 * Math.min(p.b - p.a, s.data.b - s.data.a))).map((p) => make("seg", label, { a: p.a, b: p.b, ...(ch !== null ? { ch } : {}) }, null, "smart")), [found, segs, label, ch]);
  useEffect(() => { onParts(parts); return () => onParts([]); }, [parts]); // eslint-disable-line react-hooks/exhaustive-deps
  const left = (found?.length ?? 0) - parts.length, slide = (v: number, a: number, b: number) => ({ "--f": `${((v - a) / (b - a)) * 100}%` }) as React.CSSProperties;
  return <section className="col split" style={{ gap: 18 }}><div className="row"><h2 className="grow" style={{ textTransform: "none" }}>Smart split</h2><button type="button" className="icon-btn" aria-label="Close Smart split" onClick={close}><Icon name="x" size={20} /></button></div>
    <label><span className="row"><span className="grow med">Silence between {thing}s</span><span className="f2 small num">{gap.toFixed(2)} s or more</span></span><input type="range" min={0.1} max={2} step={0.05} value={gap} style={slide(gap, 0.1, 2)} onChange={(e) => setGap(Number(e.target.value))} aria-label="Silence between parts, in seconds" /></label>
    <label><span className="row"><span className="grow med">Soft sounds</span><span className="f2 small">{quiet < 34 ? "Left out" : quiet > 66 ? "Kept" : "Some are kept"}</span></span><input type="range" min={0} max={100} step={5} value={quiet} style={slide(quiet, 0, 100)} onChange={(e) => setQuiet(Number(e.target.value))} aria-label="How many soft sounds to keep" /></label>
    <div className="col" style={{ gap: 8 }}><span className="f2 small">Label for the new {thing}s</span><div role="radiogroup" aria-label="Label for the new parts" className="row wrap" style={{ gap: 8 }}>{project.labels.map((l) => <button type="button" role="radio" aria-checked={label === l.id} className="lpill" key={l.id} style={label === l.id ? { background: l.color, color: ink(l.color) } : undefined} onClick={() => pick(l.id)}><i className="dot" style={{ background: label === l.id ? "currentColor" : l.color }} />{l.name}</button>)}</div></div>
    <div role="status" className="f2">{!found ? "Listening for silences…" : parts.length ? `${plural(parts.length, `new ${thing}`)} found.` : left ? `Every part already has a ${thing}.` : "No separate parts were found. Try a shorter silence."}{found && parts.length > 0 && left > 0 && ` ${plural(left, "part")} already marked.`}</div>
    <div className="row wrap"><Btn disabled={!parts.length} onClick={() => add(parts)}>Add {plural(parts.length, thing)}</Btn><Btn look="line" onClick={close}>Cancel</Btn></div></section>;
}

const LANGS: [string, string][] = [["", "Find the language"], ["ar", "Arabic"], ["en", "English"], ["zh", "Chinese"], ["fr", "French"], ["de", "German"], ["hi", "Hindi"], ["id", "Indonesian"], ["it", "Italian"], ["ja", "Japanese"], ["ko", "Korean"], ["fa", "Persian"], ["pt", "Portuguese"], ["ru", "Russian"], ["es", "Spanish"], ["tr", "Turkish"], ["ur", "Urdu"]];
export type Hear = { busy: { uid: string; i: number; n: number } | null; run: (list: Ann[]) => Promise<void>; stop: () => void; lang: string; setLang: (l: string) => void };
/** Transcription on this computer, one segment after another. A segment someone changed in the meantime is left alone. */
export function useHear(item: Item, doc: Doc, pid: number): Hear {
  const { say, fail } = useApp(), k = `apm-lang-${pid}`, [lang, set] = useState(() => localStorage.getItem(k) ?? ""), [busy, setBusy] = useState<Hear["busy"]>(null), job = useRef(0), now = useRef(doc); now.current = doc;
  const stop = () => { job.current++; setBusy(null); };
  useEffect(() => stop, [item.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const run = async (list: Ann[]) => {
    if (busy || !list.length) return; const mine = ++job.current; let done = 0, silent = 0;
    try {
      for (const [i, { uid }] of list.entries()) {
        const a = now.current.anns.find((x) => x.uid === uid); if (!a) continue; setBusy({ uid, i, n: list.length });
        const r = await api<{ text: string }>(`/items/${item.id}/transcribe`, { body: { a: a.data.a, b: a.data.b, ch: a.data.ch ?? null, language: lang || null } }); if (job.current !== mine) return;
        const b = now.current.anns.find((x) => x.uid === uid); if (!b || b.text !== a.text) continue; if (!r.text) { silent++; continue; }
        now.current.edit(uid, { text: r.text, source: "smart" }, `hear-${mine}`); done++;
      }
      if (list.length > 1) say(`${plural(done, "segment")} transcribed.${silent ? ` No words were heard in ${silent}.` : ""}`); else if (silent) say("No words were heard here.");
    } catch (e) { if (job.current === mine) fail(e); }
    if (job.current === mine) setBusy(null);
  };
  return { busy, run, stop, lang, setLang: (l) => { set(l); localStorage.setItem(k, l); } };
}
export const Language = ({ h }: { h: Hear }) => <Menu label="Language spoken" btnClass="btn quiet sm lang" button={<>{h.lang ? LANGS.find((l) => l[0] === h.lang)?.[1] : "Any language"}</>}>{(close) => LANGS.map(([c, n]) => <MenuItem key={c} on={h.lang === c} onClick={() => { close(); h.setLang(c); }}>{n}</MenuItem>)}</Menu>;
