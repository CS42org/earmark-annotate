import { useEffect, useMemo, useRef, useState } from "react";
import { HelperCard, useHelper } from "../ai";
import { api, file } from "../api";
import type { Item, Project } from "../api";
import { newUid, useDoc } from "../doc";
import type { Ann, Note, Work } from "../doc";
import { count, Labels, NoteBox, Notes, Rail, Tags, useActiveLabel, WorkTop } from "../frame";
import type { Queue } from "../frame";
import { bounds, clamp, size } from "../image/geo";
import type { P } from "../image/geo";
import { Stage } from "../image/Stage";
import type { Brush, StageRef } from "../image/Stage";
import { useKeys } from "../keys";
import { IMAGE_TOOLS } from "../tools";
import { Btn, Icon, Loading, Problem, useApp } from "../ui";
import { EditLabels, Skeleton } from "./ProjectDialogs";

const TIPS: Record<string, string> = { poly: "Click around the object. Enter closes it.", line: "Click along the edge. Enter finishes it.", key: "Click each point. Hold Shift for a hidden one." };

export function ImageWork({ project, item, q, reloadProject }: { project: Project; item: Item; q: Queue; reloadProject: () => Promise<void> }) {
  const { me, say, fail, state: app } = useApp(), doc = useDoc(item.id), stage = useRef<StageRef>(null), tagInput = useRef<HTMLInputElement>(null);
  const [tool, setTool] = useState(() => sessionStorage.getItem("apm-tool") ?? "box"), [label, setLabel] = useActiveLabel(project), [brush, setBrush] = useState<Brush>({ size: Math.max(6, Math.round(Math.max(item.width!, item.height!) / 40)), erase: false });
  const [hidden, setHidden] = useState(false), [k, setK] = useState(1), [draft, setDraft] = useState(0), [dlg, setDlg] = useState<"" | "labels" | "joints">(""), [pin, setPin] = useState<P | "wait" | null>(null), [note, setNote] = useState<number | null>(null), [smartAt, setSmartAt] = useState<P | null>(null);
  const smart = !!app.smart?.select, tools = IMAGE_TOOLS.filter((t) => t.id !== "smart" || smart);
  const ok = doc.work?.item.id === item.id, anns = ok ? doc.anns : [], shapes = anns.filter((a) => a.kind !== "tag"), counts = useMemo(() => count(anns), [anns]);
  const pick = (t: string) => { if (t === "tag") { tagInput.current?.focus(); return; } setTool(t); sessionStorage.setItem("apm-tool", t); if (t !== "select" && t !== "brush" && t !== "smart") doc.setSel(doc.sel.length === 1 && t === "box" ? doc.sel : []); };
  const choose = (id: number) => { setLabel(id); if (doc.sel.length) doc.edit(doc.sel.filter((u) => anns.find((a) => a.uid === u)?.kind !== "tag"), { label_id: id }); };
  const repeat = async () => {
    if (!q.prevId) return say("There is no previous file.");
    try {
      const w = await api<Work>(`/items/${q.prevId}/work`), W = item.width!, H = item.height!, inside = (a: Ann) => { const [x, y, w2, h2] = bounds(a); return a.kind === "tag" || (x + w2 <= W && y + h2 <= H); };
      const good = w.anns.filter(inside).map((a) => ({ ...a, uid: newUid(), source: "person" })); if (!good.length) return say("The previous file has no labels to repeat.");
      const tags = new Set(anns.filter((a) => a.kind === "tag").map((a) => a.text)); doc.add(...good.filter((a) => a.kind !== "tag" || !tags.has(a.text))); say(`${good.length} ${good.length === 1 ? "label" : "labels"} repeated.`);
    } catch (e) { fail(e); }
  };
  const onSmart = async (p: P, how: "new" | "plus" | "minus") => {
    if (smartAt) return; setSmartAt(p);
    const cur = doc.sel.length === 1 ? anns.find((a) => a.uid === doc.sel[0] && a.source === "smart" && a.kind === "mask") : undefined, refine = cur && (how !== "new" || hitting(cur, p, item)), points = refine ? [...(clicks.current.get(cur.uid) ?? []), [...p, how === "minus" ? 0 : 1]] : [[...p, 1]];
    try { const r = await api<{ sizes: Ann["data"][]; at: number | null }>(`/items/${item.id}/smart-select`, { body: { points } }), data = r.sizes[r.at ?? -1]; if (!data) say("Nothing stood out there. Try another point."); else { const uid = refine ? cur.uid : newUid(); clicks.current.set(uid, points); sizes.current.set(uid, r.sizes); if (refine) doc.edit(uid, { data }); else doc.add({ uid, kind: "mask", label_id: label, data, text: null, source: "smart" }); } } catch (e) { fail(e); }
    setSmartAt(null);
  };
  const h = useHelper(project, item, doc, "i.reject");
  const clicks = useRef(new Map<string, number[][]>()), sizes = useRef(new Map<string, Ann["data"][]>());
  const one = tool === "smart" && doc.sel.length === 1 ? anns.find((a) => a.uid === doc.sel[0]) : undefined, offers = one ? (sizes.current.get(one.uid) ?? []) : [], sizeAt = offers.findIndex((d) => d.x === one!.data.x && d.y === one!.data.y && d.w === one!.data.w && d.h === one!.data.h && String(d.rle) === String(one!.data.rle));
  const resize = (n: number) => { const d = sizeAt < 0 ? undefined : offers[sizeAt + n]; if (d) doc.edit(one!.uid, { data: d }, "size" + one!.uid); };
  useEffect(() => { if (tool === "smart" && smart) void api(`/items/${item.id}/smart-look`, { method: "POST" }).catch(() => {}); }, [tool, smart, item.id]);
  const resizeBrush = (f: number) => setBrush((b) => ({ ...b, size: clamp(Math.round(b.size * f), 1, 2000) }));
  useKeys({
    label: (e) => { const l = project.labels[Number(/\d$/.exec(e!.code)?.[0] ?? e!.key) - 1]; if (l) choose(l.id); }, finish: () => { if (!stage.current?.finish()) doc.setSel([]); }, cancel: () => { if (pin) setPin(null); else if (!stage.current?.cancel()) doc.setSel([]); },
    undo: () => { if (!stage.current?.back()) doc.undo?.(); }, redo: () => doc.redo?.(), remove: () => { if (!stage.current?.back()) doc.removeSel(); }, copy: () => { const s = shapes.filter((a) => doc.sel.includes(a.uid)); if (s.length) { const W = item.width!, H = item.height!, d = Math.max(4, Math.round(W / 60)); doc.add(...s.map((a) => ({ ...a, uid: newUid(), data: moved(a, d, W, H) }))); } },
    repeat: () => void repeat(), hide: () => setHidden(!hidden), comment: () => setPin(pin ? null : "wait"),
    ...Object.fromEntries(tools.map((t) => [t.action, () => pick(t.id)])), "i.erase": () => { setTool("brush"); setBrush({ ...brush, erase: tool === "brush" ? !brush.erase : true }); }, "i.smaller": () => (tool === "smart" ? resize(-1) : resizeBrush(0.8)), "i.bigger": () => (tool === "smart" ? resize(1) : resizeBrush(1.25)),
    "i.in": () => stage.current?.zoom(1.25), "i.out": () => stage.current?.zoom(0.8), "i.fit": () => stage.current?.fit(),
  });
  useEffect(() => { setPin(null); setNote(null); clicks.current.clear(); }, [item.id]);
  useEffect(() => { if (q.nextId) new Image().src = `/api/items/${q.nextId}/file`; }, [q.nextId]);
  if (doc.error) return <><WorkTop project={project} name={item.name} q={q} doc={doc} /><Problem text={doc.error} /></>;
  const n = new Map<number | null, number>(), named = shapes.map((a) => { const i = (n.get(a.label_id) ?? 0) + 1; n.set(a.label_id, i); const l = project.labels.find((x) => x.id === a.label_id); return { a, l, name: `${l?.name ?? "No label"} ${i}` }; });
  const joint = project.skeleton?.points;
  return <div className="workspace">
    <WorkTop project={project} name={item.name} q={q} doc={doc} />
    <Rail tools={tools} tool={tool} pick={pick} doc={doc} />
    <div className="canvas">
      <Stage ref={stage} item={item} src={file(item)} anns={anns} labels={project.labels} project={project} sel={doc.sel} setSel={doc.setSel} commit={ok ? doc.commit : undefined} tool={tool} label={label} brush={brush} hidden={hidden} ghosts={h.ghosts} onView={setK} onDraft={setDraft} notes={ok ? doc.work!.comments : []} activeNote={note} onNote={(x) => setNote(x.id)} onPin={pin === "wait" ? setPin : undefined} onSmart={(p, m) => void onSmart(p, m)} busyAt={smartAt}>
        {(to) => Array.isArray(pin) && <NoteBox x={to(pin)[0]} y={to(pin)[1]} onClose={() => setPin(null)} onSave={async (text) => { try { const c = await api<Note>(`/items/${item.id}/comments`, { body: { text, x: pin[0], y: pin[1] } }); doc.setNotes([...doc.work!.comments, c]); setPin(null); } catch (e) { fail(e); } }} />}
      </Stage>
      {!ok && <div className="veil"><Loading /></div>}
      {tool === "brush" && <div className="hud"><div className="seg"><button type="button" aria-pressed={!brush.erase} onClick={() => setBrush({ ...brush, erase: false })}>Paint</button><button type="button" aria-pressed={brush.erase} onClick={() => setBrush({ ...brush, erase: true })}>Erase</button></div><label className="row small" style={{ gap: 8 }}>Size<input type="range" min={0} max={100} value={Math.round((Math.log(brush.size) / Math.log(Math.max(item.width!, item.height!) / 3)) * 100)} onChange={(e) => setBrush({ ...brush, size: Math.max(1, Math.round(Math.exp((Number(e.target.value) / 100) * Math.log(Math.max(item.width!, item.height!) / 3)))) })} /></label><button type="button" className="btn quiet sm" onClick={() => { stage.current?.finish(); doc.setSel([]); }}>New area</button></div>}
      {TIPS[tool] && <div className="hud"><span className="small">{tool === "key" && joint ? <>Next: <b className="semi">{joint[draft]}</b>, {draft + 1} of {joint.length}</> : TIPS[tool]}</span>{tool === "key" && joint && <Btn look="quiet" size="sm" onClick={() => stage.current?.skip()}>Not in the picture</Btn>}{draft > 0 && (tool !== "key" || !joint) && <Btn look="quiet" size="sm" onClick={() => stage.current?.finish()}>Finish</Btn>}{tool === "key" && !draft && me.role === "owner" && <Btn look="quiet" size="sm" onClick={() => setDlg("joints")}>{joint ? "Change points" : "Name the points"}</Btn>}</div>}
      {tool === "smart" && <div className="hud"><span className="small">{smartAt ? "Finding the edge…" : "Click an object. Hold Shift to add to it, or Alt to take away."}</span>{!smartAt && offers.length > 1 && sizeAt >= 0 && <div className="row" style={{ gap: 4 }}><Btn look="quiet" size="sm" title="Smaller ([)" disabled={sizeAt === 0} onClick={() => resize(-1)}>Smaller</Btn><Btn look="quiet" size="sm" title="Bigger (])" disabled={sizeAt === offers.length - 1} onClick={() => resize(1)}>Bigger</Btn></div>}</div>}
      {pin === "wait" && <div className="hud"><span className="small">Click the image to pin a comment</span></div>}
    </div>
    <Strip q={q} />
    <aside className="panel">
      <HelperCard h={h} project={project} keyId="i.reject" />
      <Labels project={project} label={label} pick={choose} counts={counts} onEdit={me.role === "owner" ? () => setDlg("labels") : undefined} />
      <hr />
      <section><h3>On this image</h3>{!shapes.length && ok && <p className="f3 small" style={{ marginTop: 6 }}>Nothing yet. Pick a tool and draw on the image.</p>}
        <ul className="shapes">{named.map(({ a, l, name }) => <li key={a.uid} data-on={doc.sel.includes(a.uid)}><button type="button" onClick={(e) => { setTool("select"); doc.setSel(e.shiftKey ? [...new Set([...doc.sel, a.uid])] : [a.uid]); stage.current?.focus(a.uid); }}><span className="outl" style={{ borderColor: l?.color ?? "#7A8594" }} /><span className="grow cut">{name}</span><span className="f3 num">{size(a)}</span></button><button type="button" className="icon-btn" aria-label={`Delete ${name}`} onClick={() => doc.commit(anns.filter((x) => x.uid !== a.uid))}><Icon name="trash" size={18} /></button></li>)}</ul></section>
      <hr />
      <Tags project={project} doc={doc} inputRef={tagInput} what="image" />
      {!!doc.work?.comments.length && <><hr /><Notes doc={doc} active={note} onPick={(x) => setNote(x.id)} /></>}
      <p className="f3 small" style={{ marginTop: "auto", paddingTop: 12 }}>Press R to repeat the labels from the last image.</p>
    </aside>
    <div className="foot"><button type="button" className="num" style={{ minWidth: 62 }} title="Real size" onClick={() => stage.current?.zoom(1 / k)}>{Math.round(k * 100)}%</button><button type="button" onClick={() => stage.current?.fit()}>Fit</button><button type="button" aria-pressed={hidden} onClick={() => setHidden(!hidden)}>{hidden ? "Show labels" : "Hide labels"}</button></div>
    {dlg === "labels" && <EditLabels p={project} onClose={() => setDlg("")} done={reloadProject} />}
    {dlg === "joints" && <Skeleton p={project} onClose={() => setDlg("")} done={reloadProject} />}
  </div>;
}
const moved = (a: Ann, d: number, W: number, H: number) => { const [x, y, w, h] = bounds(a), dx = x + w + d <= W ? d : -Math.min(d, x), dy = y + h + d <= H ? d : -Math.min(d, y); return a.data.pts ? { ...a.data, pts: a.data.pts.map((p: number[]) => (p[2] === 0 ? p : [p[0] + dx, p[1] + dy, ...p.slice(2)])) } : { ...a.data, x: Math.round(a.data.x + dx), y: Math.round(a.data.y + dy) }; };
const hitting = (a: Ann, p: P, i: Item) => { const [x, y, w, h] = bounds(a), m = Math.max(i.width!, i.height!) * 0.04; return p[0] > x - m && p[1] > y - m && p[0] < x + w + m && p[1] < y + h + m; };

/** Small pictures of the files around this one. */
export function Strip({ q }: { q: Queue }) {
  const n = 11, from = Math.max(0, Math.min(q.i - 5, q.full.length - n)), list = q.full.slice(from, from + n);
  return <nav className="strip" aria-label="Files nearby">{list.map((id, j) => <button type="button" key={id} aria-current={id === q.full[q.i]} aria-label={`File ${from + j + 1}`} onClick={() => q.go(id)}><img src={`/api/items/${id}/thumb`} alt="" loading="lazy" draggable={false} /></button>)}</nav>;
}
