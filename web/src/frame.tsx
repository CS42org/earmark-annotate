import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { api, ink } from "./api";
import type { Item, Label, Project } from "./api";
import { flushAll, waiting } from "./doc";
import type { Ann, Doc, Note } from "./doc";
import { Key, keyOf, nice, useKeys } from "./keys";
import { Story } from "./stories";
import type { Tool } from "./tools";
import { Btn, Icon, Mascot, MeMenu, useApp, useLoad } from "./ui";

/** The files you are going through, in order, using the same filters as the library. */
export function useQueue(pid: number, id: number) {
  const [qs] = useSearchParams(), nav = useNavigate(), { fail, say } = useApp();
  const q = qs.toString();
  const get = () => api<number[]>(`/projects/${pid}/order`, { params: Object.fromEntries(new URLSearchParams(q)) }), withThis = (x: number[]) => (x.includes(id) ? x : [id, ...x]);
  const { data: order, reload } = useLoad(get, [pid, q], true);
  const full = withThis(order ?? []), i = full.indexOf(id);
  const go = (to: number) => nav(`/p/${pid}/f/${to}${q ? "?" + q : ""}`, { replace: true });
  const back = `/p/${pid}${q ? "?" + q : ""}`;
  const done = async () => {
    try {
      await flushAll();
      if (waiting(id)) return say("Your last change is not saved yet, so the file stays open. Try again in a moment.");
      await api<Item>(`/items/${id}/finish`, { method: "POST" });
      const all = order ? full : withThis(await get()), next = all[all.indexOf(id) + 1]; // the list may not have loaded yet
      if (next) go(next); else { say("That was the last file here."); nav(back); }
    } catch (e) { fail(e); }
  };
  useKeys({ prev: i > 0 ? () => go(full[i - 1]) : undefined, next: i + 1 < full.length ? () => go(full[i + 1]) : undefined, done: () => void done() });
  return { full, i, go, back, done, q, reload, prevId: full[i - 1] as number | undefined, nextId: full[i + 1] as number | undefined };
}
export type Queue = ReturnType<typeof useQueue>;

export const Crumb = ({ i, n, go }: { i: number; n: number; go: (k: number) => void }) => <div className="crumb"><button type="button" aria-label="Previous file" title="Previous (D)" disabled={i <= 0} onClick={() => go(i - 1)}><Icon name="back" size={20} /></button><span className="num med" aria-live="polite">{(i + 1).toLocaleString()} of {n.toLocaleString()}</span><button type="button" aria-label="Next file" title="Next (F)" disabled={i + 1 >= n} onClick={() => go(i + 1)}><Icon name="next" size={20} /></button></div>;

export function WorkTop({ project, name, q, doc, extra }: { project: Project; name: string; q: Queue; doc: Doc; extra?: ReactNode }) {
  const [busy, setBusy] = useState(false);
  return <header className="top work"><div className="left"><Link to={q.back} className="icon-btn" aria-label="Back to the library" style={{ marginLeft: -10 }}><Icon name="back" /></Link><strong className="cut semi" style={{ fontSize: 17, flexShrink: 0, maxWidth: "50%" }}>{project.name}</strong><span className="f2 cut">{name}</span></div>
    <div className="mid"><Crumb i={q.i} n={q.full.length} go={(k) => q.go(q.full[k])} /></div>
    <div className="right">{extra}<span className={"small " + (doc.state === "failed" ? "bad" : "f3")} role="status" style={{ whiteSpace: "nowrap" }}>{{ saved: "Saved", saving: "Saving…", failed: "Not saved yet" }[doc.state]}</span><Btn disabled={busy} style={{ minWidth: 200 }} title="Ctrl Enter" onClick={async () => { setBusy(true); await q.done(); setBusy(false); }}>Done, go to next</Btn><MeMenu /></div></header>;
}

/** The tools down the left side. Resting on one plays its story. */
export function Rail({ tools, tool, pick, doc, more }: { tools: Tool[]; tool: string; pick: (id: string) => void; doc: Doc; more?: ReactNode }) {
  const { me } = useApp(), [tip, setTip] = useState<{ t: Tool; y: number } | null>(null), timer = useRef(0), box = useRef<HTMLDivElement>(null);
  const over = (t: Tool, el: HTMLElement, wait: number) => { clearTimeout(timer.current); const y = el.offsetTop + el.offsetHeight / 2; timer.current = window.setTimeout(() => setTip({ t, y }), tip ? 40 : wait); };
  const out = () => { clearTimeout(timer.current); timer.current = window.setTimeout(() => setTip(null), 90); };
  useEffect(() => () => clearTimeout(timer.current), []);
  return <div className="rail" ref={box}>
    <div className="tools" role="toolbar" aria-label="Tools" aria-orientation="vertical">{tools.map((t) => { const k = keyOf(t.action, me.keys); return <button type="button" key={t.id} aria-pressed={tool === t.id} aria-label={`${t.name} (${nice(k).join(" ")})`} aria-describedby={tip?.t.id === t.id ? "tooltip" : undefined} onClick={() => { clearTimeout(timer.current); setTip(null); pick(t.id); }} onPointerEnter={(e) => e.pointerType !== "touch" && over(t, e.currentTarget, 320)} onPointerLeave={out} onFocus={(e) => { if (e.currentTarget.matches(":focus-visible")) over(t, e.currentTarget, 500); }} onBlur={out}><Icon name={t.icon} size={26} /><span>{nice(k).join(" ")}</span></button>; })}{more}</div>
    <div className="tools"><button type="button" aria-label="Undo" title="Undo (Ctrl Z)" disabled={!doc.undo} onClick={doc.undo}><Icon name="undo" size={26} /></button><button type="button" aria-label="Redo" title="Redo (Ctrl Shift Z)" disabled={!doc.redo} onClick={doc.redo}><Icon name="redo" size={26} /></button></div>
    {tip && <div id="tooltip" role="tooltip" className="tip" style={{ top: Math.max(0, tip.y - 100) }}><Story name={tip.t.story} seconds={3} /><div className="row" style={{ marginTop: 10 }}><strong className="semi grow" style={{ fontSize: 17 }}>{tip.t.name}</strong><Key k={keyOf(tip.t.action, me.keys)} /></div><p className="f2 small">{tip.t.what}</p></div>}
  </div>;
}

export function Labels({ project, label, pick, counts, onEdit, title = "Labels" }: { project: Project; label: number | null; pick: (id: number) => void; counts: Map<number | null, number>; onEdit?: () => void; title?: string }) {
  return <section><div className="row"><h3 className="grow">{title}</h3>{onEdit && <button type="button" className="btn quiet sm" onClick={onEdit}>Edit</button>}</div>
    {!project.labels.length && <p className="f3 small">No labels yet.</p>}
    <div role="radiogroup" aria-label="Active label">{project.labels.map((l: Label, i) => <button type="button" role="radio" aria-checked={label === l.id} className="labrow" key={l.id} onClick={() => pick(l.id)}>{i < 9 ? <kbd className="key">{i + 1}</kbd> : <span style={{ width: 28 }} />}<span className="sw" style={{ background: l.color }} /><span className="grow cut">{l.name}</span><span className="f3 num">{counts.get(l.id) ?? 0}</span></button>)}</div></section>;
}

export function Tags({ project, doc, inputRef, what }: { project: Project; doc: Doc; inputRef: React.RefObject<HTMLInputElement | null>; what: string }) {
  const [on, setOn] = useState(false), [v, setV] = useState("");
  const { data: used } = useLoad(() => api<string[]>(`/projects/${project.id}/tags`), [project.id, doc.anns.filter((a) => a.kind === "tag").length > 0]);
  const tags = doc.anns.filter((a) => a.kind === "tag" && a.text), have = new Set(tags.map((a) => a.text!.toLowerCase()));
  const add = (t: string) => { t = t.trim(); setV(""); if (!t || have.has(t.toLowerCase())) return; doc.commit([...doc.anns, { uid: crypto.randomUUID().replace(/-/g, "").slice(0, 16), kind: "tag", label_id: null, data: {}, text: t.slice(0, 80), source: "person" }]); };
  const hints = (used ?? []).filter((t) => !have.has(t.toLowerCase()) && t.toLowerCase().includes(v.trim().toLowerCase())).slice(0, 6);
  return <section><h3>Tags for the whole {what}</h3><div className="row wrap" style={{ gap: 8, marginTop: 10 }}>{tags.map((a) => <span className="tagpill" key={a.uid}>{a.text}<button type="button" aria-label={`Remove tag ${a.text}`} onClick={() => doc.commit(doc.anns.filter((x) => x.uid !== a.uid))}><Icon name="x" size={14} w={2.4} /></button></span>)}
    <input ref={inputRef} className="tagnew" aria-label="Add tag" placeholder="Add tag" value={v} maxLength={80} onFocus={() => setOn(true)} onBlur={() => setTimeout(() => setOn(false), 150)} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); add(v); } }} /></div>
    {on && !!hints.length && <div className="row wrap" style={{ gap: 6, marginTop: 8 }}>{hints.map((t) => <button type="button" className="chip" style={{ minHeight: 30, padding: "0 12px" }} key={t} onPointerDown={(e) => { e.preventDefault(); add(t); }}>{t}</button>)}</div>}</section>;
}

export const ago = (s: string) => { const d = new Date(s + "Z"), today = new Date().toDateString() === d.toDateString(), t = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); return today ? `Today at ${t}` : `${d.toLocaleDateString([], { day: "numeric", month: "short" })} at ${t}`; };

export function Notes({ doc, active, onPick }: { doc: Doc; active?: number | null; onPick?: (n: Note) => void }) {
  const { me, people, fail } = useApp(), list = doc.work?.comments ?? [], open = list.filter((n) => !n.resolved);
  const [all, setAll] = useState(false);
  if (!list.length) return null;
  const put = async (n: Note, body: object | null) => { try { if (body) { const r = await api<Note>(`/comments/${n.id}`, { method: "PATCH", body }); doc.setNotes(list.map((x) => (x.id === n.id ? r : x))); } else { await api(`/comments/${n.id}`, { method: "DELETE" }); doc.setNotes(list.filter((x) => x.id !== n.id)); } } catch (e) { fail(e); } };
  return <section><div className="row"><h3 className="grow">Comments</h3>{list.length > open.length && <button type="button" className="btn quiet sm" onClick={() => setAll(!all)}>{all ? "Hide solved" : `${list.length - open.length} solved`}</button>}</div>
    <div className="col" style={{ gap: 8, marginTop: 8 }}>{(all ? list : open).map((n) => { const who = people.find((p) => p.id === n.user_id); return <div className="sub note" key={n.id} data-on={active === n.id} style={{ opacity: n.resolved ? 0.65 : 1 }}><button type="button" className="notebody" onClick={() => onPick?.(n)}><span className="row" style={{ gap: 8 }}>{(n.x !== null || n.t !== null) && <b className="pin">{list.indexOf(n) + 1}</b>}{who && <Mascot theme={who.theme} size={22} />}<span className="semi small">{who?.name ?? "Someone"}</span><span className="f3 small">{ago(n.created_at)}</span></span><span dir="auto" style={{ display: "block", marginTop: 4, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{n.text}</span></button>
      <div className="row" style={{ gap: 0 }}><button type="button" className="btn quiet sm" onClick={() => void put(n, { resolved: !n.resolved })}>{n.resolved ? "Open again" : "Solved"}</button>{(n.user_id === me.id || me.role === "owner") && <button type="button" className="btn quiet sm" onClick={() => void put(n, null)}>Delete</button>}</div></div>; })}</div></section>;
}
/** A small box for writing a comment at a place on the file. */
export function NoteBox({ x, y, title, onSave, onClose }: { x: number; y: number; title?: string; onSave: (t: string) => Promise<void>; onClose: () => void }) {
  const [t, setT] = useState(""), [busy, setBusy] = useState(false);
  const save = async () => { if (!t.trim() || busy) return; setBusy(true); await onSave(t.trim()); setBusy(false); };
  return <div className="notebox" style={{ left: x, top: y }} onPointerDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>{title && <div className="semi small" style={{ marginBottom: 8 }}>{title}</div>}<textarea maxLength={2000} className="input" dir="auto" autoFocus aria-label="Your comment" placeholder="Your comment" rows={2} style={{ minHeight: 64 }} value={t} onChange={(e) => setT(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.stopPropagation(); void save(); } }} /><div className="row" style={{ justifyContent: "flex-end", marginTop: 8 }}><Btn look="quiet" size="sm" onClick={onClose}>Cancel</Btn><Btn size="sm" disabled={!t.trim() || busy} onClick={() => void save()}>Add</Btn></div></div>;
}
export const LabelChip = ({ label, n }: { label: Label | undefined; n: number }) => <span className="lchip" style={{ background: label?.color ?? "#7A8594", color: ink(label?.color ?? "#7A8594") }}>{label ? (n < 9 ? `${n + 1} ` : "") + label.name : "No label"}</span>;
export const count = (anns: Ann[]) => { const m = new Map<number | null, number>(); anns.forEach((a) => a.kind !== "tag" && m.set(a.label_id, (m.get(a.label_id) ?? 0) + 1)); return m; };
/** The label new shapes get. Remembered for each project while the app is open. */
export function useActiveLabel(p: Project): [number | null, (id: number) => void] {
  const [l, set] = useState<number | null>(() => Number(sessionStorage.getItem("apm-label-" + p.id)) || null);
  return [p.labels.some((x) => x.id === l) ? l : (p.labels[0]?.id ?? null), (id) => { set(id); sessionStorage.setItem("apm-label-" + p.id, String(id)); }];
}
