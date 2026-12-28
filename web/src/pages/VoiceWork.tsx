import { memo, useEffect, useMemo, useRef, useState } from "react";
import { HelperCard, useHelper } from "../ai";
import { api, ink, remembered } from "../api";
import type { Item, Project, VoiceType } from "../api";
import { make, newUid, useDoc } from "../doc";
import type { Ann, Doc, Note, Work } from "../doc";
import { count, Labels, NoteBox, Notes, Rail, Tags, useActiveLabel, WorkTop } from "../frame";
import type { Queue } from "../frame";
import { nice, useKeys } from "../keys";
import { typing } from "../lib";
import { VOICE_TOOLS } from "../tools";
import { Btn, Dialog, Icon, Loading, Menu, MenuItem, Problem, Toggle, useApp } from "../ui";
import { parseStamp, stamp, useCurves, useMeasured } from "../voice/data";
import { usePlayer } from "../voice/player";
import type { Player } from "../voice/player";
import { PlayerBar } from "../voice/PlayerBar";
import { hz, Timeline } from "../voice/Timeline";
import type { LineRef, RowId } from "../voice/Timeline";
import { Language, SplitPanel, useHear } from "../voice/Smart";
import type { Hear } from "../voice/Smart";
import { EditLabels } from "./ProjectDialogs";

export const THING: Record<VoiceType, string> = { speech: "segment", health: "part", clip: "clip", sounds: "sound" };
const ORDER: RowId[] = ["wave", "freq", "pitch", "loud", "who", "parts", "words", "sounds", "marks"];
const FIRST: Record<VoiceType, RowId[]> = { speech: ["wave", "freq", "who", "words"], health: ["wave", "pitch", "loud", "parts", "marks"], clip: ["wave", "freq"], sounds: ["wave", "freq", "sounds"] };
/** Rows a person can turn on or off in any project. */
export const EXTRA: [RowId, string][] = [["freq", "Frequency"], ["pitch", "Pitch"], ["loud", "Loudness"], ["words", "Words"], ["marks", "Markers"]];
export function rowsFor(type: VoiceType, anns: Ann[], flip: RowId[] = []): RowId[] {
  const on = new Set(FIRST[type]); flip.forEach((r) => (on.has(r) ? on.delete(r) : on.add(r)));
  if (anns.some((a) => a.kind === "flag")) on.add("marks"); if (anns.some((a) => a.kind === "freq")) on.add("sounds"); return ORDER.filter((r) => on.has(r));
}
export function useFlip(project: Project) {
  const k = `apm-rows-${project.id}`, [flip, set] = useState<RowId[]>(() => remembered<RowId[]>(k, Array.isArray, []));
  return [flip, (r: RowId) => { const n = flip.includes(r) ? flip.filter((x) => x !== r) : [...flip, r]; set(n); localStorage.setItem(k, JSON.stringify(n)); }] as const;
}

export function VoiceWork({ project, item, q, reloadProject }: { project: Project; item: Item; q: Queue; reloadProject: () => Promise<void> }) {
  const { me, say, fail, state: app } = useApp(), doc = useDoc(item.id), line = useRef<LineRef>(null), tagInput = useRef<HTMLInputElement>(null), type = project.voice_type ?? "speech", thing = THING[type], clip = type === "clip";
  const [ch, setCh] = useState<number | null>(null), [top, setTop] = useState(() => Number(localStorage.getItem("apm-top")) || 8000), player = usePlayer(item, ch);
  const [tool, setTool] = useState(() => (clip ? "select" : (sessionStorage.getItem("apm-vtool-" + type) ?? (type === "sounds" ? "freq" : "seg")))), [label, setLabel] = useActiveLabel(project), [hidden, setHidden] = useState(false), [dlg, setDlg] = useState<"" | "labels" | "pitch">(""), [pin, setPin] = useState<number | null>(null), [note, setNote] = useState<number | null>(null), [live, setLive] = useState<Ann | null>(null);
  const [auto, setAuto] = useState(() => localStorage.getItem(`apm-auto-${me.id}`) !== "0"), [go, setGo] = useState(() => localStorage.getItem(`apm-go-${me.id}`) !== "0");
  const ok = doc.work?.item.id === item.id, anns = ok ? doc.anns : NONE, counts = useMemo(() => count(anns), [anns]);
  const list = useMemo(() => anns.filter((a) => a.kind !== "tag").sort((a, b) => start(a) - start(b)), [anns]), segs = useMemo(() => list.filter((a) => a.kind === "seg"), [list]);
  const cur0 = list.find((a) => a.uid === doc.sel[0]), cur = live && cur0 && live.uid === cur0.uid ? live : cur0, range = cur && cur.kind !== "flag" ? { a: cur.data.a, b: cur.data.b } : null;
  const [flip, setFlip] = useFlip(project), rows = useMemo(() => rowsFor(type, anns, flip), [type, anns, flip]), range2 = project.pitch.join("-"), curves = useCurves(item, ch, rows.includes("pitch") || rows.includes("loud"), range2);
  const tools = clip ? [] : VOICE_TOOLS.filter((t) => (t.id !== "text" || rows.includes("words")) && (t.id !== "freq" || rows.includes("freq")));
  const more = <Menu button={<><Icon name="plus" size={22} /><span>More</span></>} btnClass="more" label="Show more rows">{() => EXTRA.map(([r, n]) => <MenuItem key={r} on={rows.includes(r)} onClick={() => setFlip(r)}>{n}</MenuItem>)}</Menu>;

  const [splitting, setSplitting] = useState(false), [parts, setParts] = useState<Ann[]>(NONE), hear = useHear(item, doc, project.id), speaks = type === "speech" && !!app.smart?.speech, mute = segs.filter((s) => !s.text), helper = useHelper(project, item, doc, "v.reject", () => { if (clip && go) setTimeout(() => void q.done(), 160); }), ghosts = useMemo(() => (splitting ? parts.map((p) => ({ ann: p, color: project.labels.find((l) => l.id === p.label_id)?.color })) : helper.ghosts), [splitting, parts, helper.ghosts, project.labels]);

  const choose = (id: number) => {
    if (clip) { const old = anns.find((a) => a.kind === "tag" && a.label_id !== null), same = old?.label_id === id; doc.commit([...anns.filter((a) => a !== old), ...(same ? [] : [make("tag", id, {})])]); if (!same && go) setTimeout(() => void q.done(), 160); return; }
    setLabel(id); if (cur0) doc.edit(cur0.uid, { label_id: id });
  };
  const cut = () => {
    const t = player.t(), a = [cur0, ...segs].find((s) => s?.kind === "seg" && t > s.data.a + 0.01 && t < s.data.b - 0.01); if (!a) return say(`Move the playhead inside a ${thing} first.`);
    const [one, two] = halves(a.text, (t - a.data.a) / (a.data.b - a.data.a)), b = { ...a, uid: newUid(), data: { ...a.data, a: r4(t) }, text: two }; doc.commit(anns.flatMap((x) => (x.uid === a.uid ? [{ ...a, data: { ...a.data, b: r4(t) }, text: one }, b] : [x]))); doc.setSel([b.uid]);
  };
  const join = () => { const i = segs.findIndex((s) => s.uid === cur0?.uid), a = segs[i], b = segs.slice(i + 1).find((s) => s.data.ch === a?.data.ch); if (!a || !b) return say(`Choose a ${thing} that has another one after it.`); doc.commit(anns.filter((x) => x.uid !== b.uid).map((x) => (x.uid === a.uid ? { ...a, data: { ...a.data, b: Math.max(a.data.b, b.data.b) }, text: [a.text, b.text].filter(Boolean).join(" ") || null } : x))); };
  const flag = () => { const f = make("flag", null, { t: r4(player.t()) }); doc.add(f); if (!player.playing) setTimeout(() => document.getElementById("seg-text")?.focus(), 30); };
  const text = () => { if (!cur0 && segs.length) { const t = player.t(); pickSeg(segs.find((s) => s.data.b > t) ?? segs[0]); } setTimeout(() => document.getElementById("seg-text")?.focus(), 30); };
  const pick = (t: string) => { if (t === "split") { doc.setSel([]); setSplitting(!splitting); return; } setSplitting(false); if (t === "cut") cut(); else if (t === "flag") flag(); else if (t === "text") text(); else if (t === "tag") tagInput.current?.focus(); else { setTool(t); sessionStorage.setItem("apm-vtool-" + type, t); } };
  const pickSeg = (a: Ann, listen = false) => { doc.setSel([a.uid]); line.current?.show(start(a), a.kind === "flag" ? start(a) : a.data.b); player.seek(start(a)); if (listen && a.kind !== "flag") player.play({ a: a.data.a, b: a.data.b }); };
  const step = (n: number, listen = false) => { const i = list.findIndex((a) => a.uid === cur0?.uid), a = i < 0 ? (n > 0 ? (list.find((x) => start(x) >= player.t() - 0.01) ?? list[0]) : list.at(-1)) : list[i + n]; if (a) pickSeg(a, listen); return !!a; };
  const repeat = async () => {
    if (!q.prevId) return say("There is no previous file.");
    try { const w = await api<Work>(`/items/${q.prevId}/work`), had = new Set(anns.filter((a) => a.kind === "tag").map((a) => `${a.label_id}${a.text}`)), good = w.anns.filter((a) => (a.kind === "tag" ? !had.has(`${a.label_id}${a.text}`) && !(clip && anns.some((x) => x.kind === "tag" && x.label_id !== null)) : (a.data.b ?? a.data.t) <= item.duration!)).map((a) => ({ ...a, uid: newUid(), source: "person" })); if (!good.length) return say("The previous file has no labels to repeat."); doc.add(...good); say(`${good.length} ${good.length === 1 ? "label" : "labels"} repeated.`); } catch (e) { fail(e); }
  };
  const speed = (n: number) => { const s = [0.5, 0.75, 1, 1.25, 1.5, 2], i = s.indexOf(player.speed) + n; if (s[i]) player.setSpeed(s[i]); };
  useKeys({
    label: (e) => { const l = project.labels[Number(/\d$/.exec(e!.code)?.[0] ?? e!.key) - 1]; if (l) choose(l.id); }, cancel: () => { if (pin !== null) setPin(null); else if (splitting) setSplitting(false); else if (!line.current?.cancel()) doc.setSel([]); }, finish: clip ? undefined : () => { if (cur0) text(); },
    undo: () => doc.undo?.(), redo: () => doc.redo?.(), remove: () => doc.removeSel(), repeat: () => void repeat(), hide: () => setHidden(!hidden), comment: () => setPin(player.t()),
    copy: clip ? undefined : () => { if (cur0?.kind !== "seg" && cur0?.kind !== "freq") return; const w = cur0.data.b - cur0.data.a, a = cur0.data.b + w <= item.duration! ? cur0.data.b : Math.max(0, cur0.data.a - w); doc.add({ ...cur0, uid: newUid(), data: { ...cur0.data, a: r4(a), b: r4(Math.min(item.duration!, a + w)) } }); },
    "v.play": () => player.toggle(player.loop ? range : null), "v.playsel": () => (range ? player.play(range) : player.toggle()), "v.loop": () => player.setLoop(!player.loop), "v.back": () => player.seek(player.t() - 1), "v.fwd": () => player.seek(player.t() + 1), "v.slower": () => speed(-1), "v.faster": () => speed(1),
    ...Object.fromEntries(tools.map((t) => [t.action, () => pick(t.id)])), ...(clip ? {} : { "v.join": join }), ...(speaks ? { "v.hear": () => (cur0?.kind === "seg" ? void hear.run([cur0]) : say("Choose a segment first.")) } : {}), "v.in": () => line.current?.zoom(1.4), "v.out": () => line.current?.zoom(1 / 1.4), "v.fit": () => line.current?.fit(),
  });
  useEffect(() => { const f = (e: KeyboardEvent) => { if ((e.key !== "ArrowDown" && e.key !== "ArrowUp") || typing(e) || e.ctrlKey || e.altKey || document.querySelector('dialog[open], [role="menu"]') || (e.target as HTMLElement).closest?.('[role="radiogroup"], [role="toolbar"]')) return; e.preventDefault(); step(e.key === "ArrowDown" ? 1 : -1); }; window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f); });
  useEffect(() => { setPin(null); setNote(null); setLive(null); setSplitting(false); if (clip && auto) { const t = setTimeout(() => player.play(), 250); return () => clearTimeout(t); } }, [item.id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (doc.error) return <><WorkTop project={project} name={item.name} q={q} doc={doc} /><Problem text={doc.error} /></>;
  const bar = <PlayerBar item={item} player={player} range={range} thing={thing} ch={ch} setCh={setCh} top={top} setTop={(t) => { setTop(t); localStorage.setItem("apm-top", String(t)); }} fit={() => line.current?.fit()} showTop={rows.includes("freq")} />;
  const chosen = anns.find((a) => a.kind === "tag" && a.label_id !== null)?.label_id;
  return <div className={"workspace voice" + (clip ? " clip" : "")}>
    <WorkTop project={project} name={item.name} q={q} doc={doc} />
    {clip ? null : <Rail tools={tools} tool={splitting ? "split" : tool} pick={pick} doc={doc} more={more} />}
    <div className="canvas line"><Timeline ref={line} item={item} anns={anns} labels={project.labels} rows={rows} player={player} ch={ch} top={top} curves={curves} tall={type === "sounds" ? "freq" : undefined} sel={doc.sel} setSel={doc.setSel} commit={ok && !clip ? doc.commit : undefined} tool={splitting ? "select" : tool} ghosts={ghosts} label={label} hidden={hidden} notes={ok ? doc.work!.comments : []} activeNote={note} onNote={(n) => setNote(n.id)} onDrag={setLive} />
      {!ok && <div className="veil"><Loading /></div>}
      {pin !== null && <NoteBox x={140} y={90} title={`At ${stamp(pin, 1)}`} onClose={() => setPin(null)} onSave={async (t) => { try { const c = await api<Note>(`/items/${item.id}/comments`, { body: { text: t, t: pin } }); doc.setNotes([...doc.work!.comments, c]); setPin(null); } catch (e) { fail(e); } }} />}</div>
    <div className="under">{bar}<p className="f3 small" style={{ textAlign: "center", marginTop: 8 }}>{clip ? "Press a number to choose. Press it again to take it back." : cur?.kind === "seg" ? `Drag a white handle to fix where a ${thing} starts or ends. Hold Shift for finer steps.` : tool === "freq" ? "Drag in the Frequency row to draw around one sound." : `Drag across the wave to mark a ${thing}.`}</p></div>
    <aside className="panel">
      {!splitting && <HelperCard h={helper} project={project} keyId="v.reject" show={(s) => { line.current?.show(s.ann.data.a, s.ann.data.b); player.play({ a: s.ann.data.a, b: s.ann.data.b }); }} />}
      {clip ? <>
        <section><h2>What do you hear?</h2><div role="radiogroup" aria-label="Label for the whole clip" className="col bigs">{project.labels.map((l, i) => <button type="button" role="radio" key={l.id} aria-checked={chosen === l.id} style={{ "--c": l.color, "--i": ink(l.color) } as React.CSSProperties} onClick={() => choose(l.id)}>{i < 9 && <kbd className="key">{i + 1}</kbd>}<span className="grow cut">{l.name}</span>{chosen === l.id && <Icon name="check" size={24} w={2.6} />}</button>)}</div>{me.role === "owner" && <button type="button" className="btn quiet sm" style={{ marginTop: 6 }} onClick={() => setDlg("labels")}>Edit labels</button>}</section><hr />
        <label className="row small"><span className="grow med">Go on after I choose</span><Toggle on={go} label="Go on after I choose" set={(v) => { setGo(v); localStorage.setItem(`apm-go-${me.id}`, v ? "1" : "0"); }} /></label>
        <label className="row small"><span className="grow med">Play each clip when it opens</span><Toggle on={auto} label="Play each clip when it opens" set={(v) => { setAuto(v); localStorage.setItem(`apm-auto-${me.id}`, v ? "1" : "0"); }} /></label>
      </> : splitting && ok ? <SplitPanel item={item} ch={ch} segs={segs} thing={thing} project={project} label={label} pick={setLabel} onParts={setParts} close={() => setSplitting(false)} add={(p) => { doc.add(...p); doc.setSel([p[0].uid]); setSplitting(false); player.seek(p[0].data.a); }} /> : cur ? <Editor hear={speaks ? hear : undefined} key={cur.uid} a={cur} i={list.filter((x) => x.kind === cur.kind).findIndex((x) => x.uid === cur.uid)} n={list.filter((x) => x.kind === cur.kind).length} project={project} doc={doc} item={item} thing={thing} choose={choose} player={player} step={step} type={type} onRange={me.role === "owner" ? () => setDlg("pitch") : undefined} />
        : <Labels project={project} label={label} pick={choose} counts={counts} onEdit={me.role === "owner" ? () => setDlg("labels") : undefined} />}
      {!clip && !splitting && <><hr /><section className="alls"><h3>All {list.some((a) => a.kind !== "seg") ? "labels" : thing + "s"}</h3>{!list.length && ok && <p className="f3 small" style={{ marginTop: 6 }}>Nothing yet. Drag across the wave to mark the first one.</p>}{speaks && (hear.busy && hear.busy.n > 1 ? <div className="row small" style={{ marginTop: 8 }}><span className="grow f2" role="status">Transcribing {hear.busy.i + 1} of {hear.busy.n}…</span><button type="button" className="link" onClick={hear.stop}>Stop</button></div> : mute.length > 1 ? <div className="row small" style={{ marginTop: 6 }}><button type="button" className="link grow" style={{ textAlign: "left" }} disabled={!!hear.busy} onClick={() => void hear.run(mute)}>Transcribe {mute.length} empty segments</button><Language h={hear} /></div> : null)}<ul>{list.map((a) => <SegRow key={a.uid} a={a} on={a.uid === cur?.uid} name={project.labels.find((l) => l.id === a.label_id)?.name ?? (a.kind === "flag" ? "Marker" : "No label")} color={project.labels.find((l) => l.id === a.label_id)?.color ?? "#7A8594"} pick={() => pickSeg(a)} />)}</ul></section></>}
      <hr /><Tags project={project} doc={doc} inputRef={tagInput} what="clip" />
      {!!doc.work?.comments.length && <><hr /><Notes doc={doc} active={note} onPick={(n) => { setNote(n.id); if (n.t !== null) { player.seek(n.t); line.current?.show(n.t); } }} /></>}
    </aside>
    {dlg === "pitch" && <PitchRange p={project} onClose={() => setDlg("")} done={reloadProject} />}{dlg === "labels" && <EditLabels p={project} onClose={() => setDlg("")} done={reloadProject} />}
  </div>;
}
const NONE: Ann[] = [];
const start = (a: Ann): number => a.data.a ?? a.data.t ?? 0, r4 = (n: number) => Math.round(n * 1e4) / 1e4;
/** Shares the words between two halves, by time. */
const halves = (s: string | null, f: number): [string | null, string | null] => { const w = (s ?? "").split(/\s+/).filter(Boolean); if (w.length < 2) return [s, null]; const k = Math.min(w.length - 1, Math.max(1, Math.round(w.length * f))); return [w.slice(0, k).join(" "), w.slice(k).join(" ")]; };
const SegRow = memo(function SegRow({ a, on, name, color, pick }: { a: Ann; on: boolean; name: string; color: string; pick: () => void }) { const el = useRef<HTMLLIElement>(null); useEffect(() => { const l = el.current, u = l?.parentElement; if (on && l && u) { const a = l.offsetTop - u.offsetTop; if (a < u.scrollTop) u.scrollTop = a; else if (a + l.offsetHeight > u.scrollTop + u.clientHeight) u.scrollTop = a + l.offsetHeight - u.clientHeight; } }, [on]); return <li ref={el} data-on={on}><button type="button" onClick={pick}><i style={{ background: color }} /><span className="f3 num">{stamp(start(a), 0)}</span><span className="cut grow" dir="auto">{a.text || name}</span></button></li>; }, (p, n) => p.a === n.a && p.on === n.on && p.name === n.name && p.color === n.color);

export function TimeField({ label, v, set, unit }: { label: string; v: number; set: (v: number) => string | void; unit?: "hz" }) {
  const { say } = useApp(), show = unit ? String(Math.round(v)) : stamp(v), [t, setT] = useState<string | null>(null), done = () => { if (t !== null) { const n = unit ? Number(t.replace(",", ".")) : parseStamp(t); if (t.trim() !== show) { const wrong = n === null || !Number.isFinite(n) || n < 0 || !t.trim() ? (unit ? "Write a number, such as 300." : "Write a time, such as 1.25 or 0:01.25.") : set(n); if (wrong) say(wrong); } setT(null); } };
  return <label className="col grow" style={{ gap: 4 }}><span className="f2 small">{label}</span><input className="input num" style={{ minHeight: 44, padding: "0 12px", fontWeight: 500 }} inputMode="decimal" value={t ?? show} onFocus={(e) => e.target.select()} onChange={(e) => setT(e.target.value)} onBlur={done} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLElement).blur(); if (e.key === "Escape") setT(null); }} /></label>;
}
function Editor({ hear, a, i, n, project, doc, item, thing, choose, player, step, type, onRange }: { hear?: Hear; a: Ann; i: number; n: number; project: Project; doc: Doc; item: Item; thing: string; choose: (id: number) => void; player: Player; step: (n: number, listen?: boolean) => boolean; type: VoiceType; onRange?: () => void }) {
  const speech = type === "speech", health = type === "health" && a.kind === "seg", words = speech || !health;
  const d = a.data, dur = item.duration!, flag = a.kind === "flag", data = (x: object) => doc.edit(a.uid, { data: { ...d, ...x } });
  return <section className="col" style={{ gap: 14 }}><div className="row"><h2 className="grow" style={{ textTransform: "none" }}>{flag ? "Marker" : a.kind === "freq" ? "Frequency box" : thing[0].toUpperCase() + thing.slice(1)} {i + 1} of {n}</h2><button type="button" className="icon-btn" aria-label={`Delete this ${flag ? "marker" : thing}`} title="Delete" onClick={() => doc.removeSel()}><Icon name="trash" size={20} /></button></div>
    {!flag && <div role="radiogroup" aria-label="Label" className="row wrap" style={{ gap: 8 }}>{project.labels.map((l, k) => <button type="button" role="radio" aria-checked={a.label_id === l.id} className="lpill" key={l.id} title={k < 9 ? nice(String(k + 1)).join("") : undefined} style={a.label_id === l.id ? { background: l.color, color: ink(l.color) } : undefined} onClick={() => choose(l.id)}><i className="dot" style={{ background: a.label_id === l.id ? "currentColor" : l.color }} />{l.name}</button>)}</div>}
    <div className="row">{flag ? <TimeField label="At" v={d.t} set={(t) => data({ t: Math.min(dur, t) })} /> : <><TimeField label="Starts" v={d.a} set={(t) => (t < d.b ? data({ a: t }) : "The start must be before the end.")} /><TimeField label="Ends" v={d.b} set={(t) => (t > d.a ? data({ b: Math.min(dur, t) }) : "The end must be after the start.")} /></>}</div>
    {a.kind === "freq" && <div className="row"><TimeField unit="hz" label="Lowest, Hz" v={d.lo} set={(v) => (v < d.hi ? data({ lo: v }) : "The lowest must be below the highest.")} /><TimeField unit="hz" label="Highest, Hz" v={d.hi} set={(v) => (v > d.lo ? data({ hi: Math.min(v, (item.rate ?? 16000) / 2) }) : "The highest must be above the lowest.")} /></div>}
    {health && <Measurements item={item} a={a} project={project} onRange={onRange} />}{health && <Ratings a={a} set={(r) => data({ r })} />}
    <div className="col" style={{ gap: 6 }}><label className="f2 small" htmlFor="seg-text">{flag ? "Name" : speech && a.kind === "seg" ? "What was said" : "Note"}</label>
      <textarea id="seg-text" maxLength={20000} className="input" dir="auto" rows={flag || !words ? 1 : 3} style={{ fontSize: 17, minHeight: flag || !words ? 48 : 104 }} placeholder={flag ? "Pitch break" : ""} value={a.text ?? ""} onChange={(e) => doc.edit(a.uid, { text: e.target.value || null, ...(a.source === "smart" ? { source: "person" } : {}) }, "text" + a.uid)} onKeyDown={(e) => {
        if (e.ctrlKey && e.code === "Space") { e.preventDefault(); e.stopPropagation(); if (player.playing) player.pause(); else player.play(flag ? null : { a: d.a, b: d.b }); }
        else if (e.key === "Enter" && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.nativeEvent.isComposing) { e.preventDefault(); e.stopPropagation(); if (a.source === "smart" && a.text) doc.edit(a.uid, { source: "person" }); if (flag) (e.target as HTMLElement).blur(); else if (step(1, speech)) setTimeout(() => document.getElementById("seg-text")?.focus(), 40); }
        else if (e.altKey && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); if (step(e.key === "ArrowDown" ? 1 : -1, speech)) setTimeout(() => document.getElementById("seg-text")?.focus(), 40); }
      }} />{speech && a.kind === "seg" && a.source === "smart" && a.text && <span className="small" style={{ color: "var(--warn)" }}>Written by the app. Check it, then press Enter.</span>}{hear && a.kind === "seg" && <div className="row wrap" style={{ gap: 4 }}><Btn look="line" size="sm" disabled={!!hear.busy} onClick={() => void hear.run([a])}>{hear.busy?.uid === a.uid ? "Listening…" : "Transcribe this segment"}</Btn><Language h={hear} /></div>}{speech && a.kind === "seg" && <span className="f3 small">Ctrl Space plays it. Enter goes to the next one.</span>}{a.kind === "freq" && <span className="f3 small">{hz(d.lo)} to {hz(d.hi)}</span>}</div></section>;
}

function Measurements({ item, a, project, onRange }: { item: Item; a: Ann; project: Project; onRange?: () => void }) {
  const { m, error } = useMeasured(item, a.data.a, a.data.b, a.data.ch, project.pitch.join("-")), f = (v: number | null | undefined, unit: string, d = 0) => (v === null || v === undefined ? "–" : `${v.toFixed(d)}${unit}`);
  const rows: [string, string, string][] = [["Average pitch", f(m?.pitch, " Hz"), "How many times the voice repeats in a second, on average"], ["Pitch range", m?.low ? `${m.low.toFixed(0)} to ${m.high!.toFixed(0)} Hz` : "–", "The lowest and highest pitch found"], ["Loudness", f(m?.loud, " dB"), "On the scale most voice tools use. It depends on the microphone, so compare only recordings made the same way."], ["Pitch wobble (jitter)", f(m?.jitter, "%", 2), "How much the length of a voice period changes from one to the next"], ["Loudness wobble (shimmer)", f(m?.shimmer, "%", 1), "How much the strength of a voice period changes from one to the next"], ["Tone to noise (HNR)", f(m?.hnr, " dB", 1), "How much clear tone there is compared with noise. Higher means clearer."]];
  return <div className="measures" aria-label="Measurements" role="group"><h3>Measurements</h3>{error ? <p className="f3 small">This part could not be measured.</p> : <dl style={{ opacity: m ? 1 : 0.5 }}>{rows.map(([n, v, why]) => <div key={n} title={why}><dt>{n}</dt><dd className="num">{v}</dd></div>)}</dl>}
    {m && m.pitch === null && !error && <p className="small f2">No steady voice was found in this part.</p>}<p className="f3 small">Measurements describe the recording. They are not a diagnosis.{onRange && <> <button type="button" className="link" onClick={onRange}>Pitch from {project.pitch[0]} to {project.pitch[1]} Hz</button></>}</p></div>;
}
const RATE: ["rough" | "breathy" | "strained", string][] = [["rough", "Rough"], ["breathy", "Breathy"], ["strained", "Strained"]];
function Ratings({ a, set }: { a: Ann; set: (r: Record<string, number> | undefined) => void }) {
  const r: Record<string, number> = a.data.r ?? {};
  return <div className="rates"><div className="row"><h3 className="grow">How it sounds</h3><span className="f3 small">0 is none, 3 is strong</span></div>{RATE.map(([k, n]) => <div className="row" key={k} role="radiogroup" aria-label={n}><span className="grow">{n}</span>{[0, 1, 2, 3].map((v) => <button type="button" role="radio" key={v} aria-checked={r[k] === v} aria-label={`${n} ${v}`} onClick={() => { const { [k]: old, ...rest } = r, next = old === v ? rest : { ...r, [k]: v }; set(Object.keys(next).length ? next : undefined); }}>{v}</button>)}</div>)}</div>;
}
const RANGES: [string, number, number][] = [["Most adult voices", 75, 600], ["Low voices", 50, 300], ["Children and high voices", 100, 1000]];
function PitchRange({ p, onClose, done }: { p: Project; onClose: () => void; done: () => Promise<void> }) {
  const { fail, say } = useApp(), [v, setV] = useState<[string, string]>([String(p.pitch[0]), String(p.pitch[1])]);
  return <Dialog title="Pitch to look for" onClose={onClose}><p className="f2">If the pitch line jumps to double or half, a narrower range usually fixes it. Everyone in this project uses the same range, so results can be compared.</p>
    <div className="col" role="radiogroup" aria-label="Voices" style={{ gap: 8 }}>{RANGES.map(([n, a, b]) => <button type="button" role="radio" className="choice" key={n} aria-checked={Number(v[0]) === a && Number(v[1]) === b} onClick={() => setV([String(a), String(b)])}><span className="grow semi">{n}</span><span className="f2 num">{a} to {b} Hz</span></button>)}</div>
    <div className="row">{["Lowest, Hz", "Highest, Hz"].map((n, i) => <label key={n} className="col grow" style={{ gap: 4 }}><span className="f2 small">{n}</span><input className="input num" inputMode="numeric" value={v[i]} onChange={(e) => setV(i ? [v[0], e.target.value] : [e.target.value, v[1]])} /></label>)}</div>
    <footer><Btn look="line" onClick={onClose}>Cancel</Btn><Btn onClick={async () => { const [lo, hi] = v.map((x) => (x.trim() ? Number(x) : NaN)); if (!(lo >= 30 && lo <= 500 && hi >= 100 && hi <= 2000)) return say("The lowest can be 30 to 500 Hz, and the highest 100 to 2,000 Hz."); if (hi < lo * 1.5) return say("The highest pitch must be well above the lowest."); try { await api(`/projects/${p.id}`, { method: "PATCH", body: { pitch: [lo, hi] } }); await done(); onClose(); } catch (e) { fail(e); } }}>Save</Btn></footer></Dialog>;
}
