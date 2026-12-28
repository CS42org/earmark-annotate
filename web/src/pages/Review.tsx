import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { api, clock, file, plural, thumb } from "../api";
import type { Item, Project } from "../api";
import { useDoc } from "../doc";
import type { Ann, Doc, Note } from "../doc";
import { ago, Crumb, NoteBox, Notes } from "../frame";
import { size } from "../image/geo";
import type { P } from "../image/geo";
import { Stage } from "../image/Stage";
import type { StageRef } from "../image/Stage";
import { useKeys } from "../keys";
import { Btn, Loading, Mascot, MeMenu, Problem, Seg, Top, useApp, useLoad, WaveThumb } from "../ui";
import { Icon } from "../ui";
import { stamp, useCurves } from "../voice/data";
import { usePlayer } from "../voice/player";
import { PlayerBar } from "../voice/PlayerBar";
import { Timeline } from "../voice/Timeline";
import type { LineRef } from "../voice/Timeline";
import { rowsFor, THING } from "./VoiceWork";

type Row = Item & { labels: number; author_id: number | null };
type Queue = { kind: "image" | "voice"; items: Row[]; approved: number; sent_back: number };
const DID: Record<string, string> = { started: "started it", finished: "finished it", approved: "approved it", sent_back: "sent it back", reopened: "opened it again", opened: "opened it" };

export function Review() {
  const pid = Number(useParams().pid), { me } = useApp(), also = Number(useSearchParams()[0].get("file")) || undefined;
  const p = useLoad(() => api<Project>(`/projects/${pid}`), [pid]), q = useLoad(() => api<Queue>(`/projects/${pid}/review`, { params: { also } }), [pid, also]);
  const [who, setWho] = useState("0"), [cur, setCur] = useState<number | null>(also ?? null), { people } = useApp();
  if (p.error || q.error || me.role === "annotator") return <><Top /><Problem text={p.error || q.error || "Only a reviewer or the owner can check files"} /></>;
  if (!p.data || !q.data) return <><Top /><Loading /></>;
  const authors = [...new Set(q.data.items.map((i) => i.author_id))].map((id) => people.find((x) => x.id === id)).filter((x) => !!x);
  const list = q.data.items.filter((i) => who === "0" || String(i.author_id) === who), item = list.find((i) => i.id === cur) ?? list[0];
  const decided = async (id: number) => { const k = list.findIndex((i) => i.id === id), n = list[k + 1] ?? list[k - 1]; setCur(n?.id ?? null); await q.reload(); };
  const i = list.indexOf(item);
  return <>
    <header className="top work"><div className="left"><Link to={`/p/${pid}`} className="icon-btn" aria-label="Back to the library" style={{ marginLeft: -10 }}><Icon name="back" /></Link><strong className="cut semi" style={{ fontSize: 17 }}>{p.data.name}</strong><span className="f2">Review</span></div><div className="mid">{!!list.length && <Crumb i={i} n={list.length} go={(k) => setCur(list[k].id)} />}</div><div className="right"><MeMenu /></div></header>
    {!item ? <div className="empty"><Mascot theme={me.theme} size={120} /><h2>Nothing is waiting for review</h2><p style={{ maxWidth: 520 }}>{q.data.approved || q.data.sent_back ? `You approved ${plural(q.data.approved, "file")} today${q.data.sent_back ? ` and sent back ${q.data.sent_back}` : ""}.` : "When someone on your team finishes a file, it waits here. If you work alone, a finished file counts as done straight away."}</p><Link className="btn" to={`/p/${pid}`}>Back to the library</Link></div> :
      <main className="review">
        <aside className="card queue"><h2>{q.data.items.filter((x) => x.status === "review").length.toLocaleString()} to review</h2>
          {authors.length > 1 && <Seg label="Whose work" value={who} set={(v) => { setWho(v); setCur(null); }} options={[["0", "Everyone"], ...authors.slice(0, 3).map((a) => [String(a.id), a.name] as [string, string])]} />}
          <div className="qlist">{list.map((x) => <button type="button" key={x.id} aria-current={x.id === item.id} onClick={() => setCur(x.id)}>{q.data!.kind === "image" ? <img className="pic" alt="" loading="lazy" src={thumb(x)} style={{ width: 96, height: 60 }} /> : <span className="pic wave" style={{ width: 96, height: 60 }}><WaveThumb peaks={x.peaks} /></span>}<span className="grow"><span className="med cut" style={{ display: "block" }}>{x.name}</span><span className="f3 small">{[people.find((y) => y.id === x.author_id)?.name, plural(x.labels, "label")].filter(Boolean).join(", ")}</span></span></button>)}</div>
          <div className="today"><span className="f3">Today</span><div className="row"><span className="grow">Approved</span><b className="semi">{q.data.approved}</b></div><div className="row"><span className="grow">Sent back</span><b className="semi">{q.data.sent_back}</b></div></div></aside>
        <Check key={item.id} project={p.data} item={item} decided={decided} next={i + 1 < list.length ? () => setCur(list[i + 1].id) : undefined} prev={i > 0 ? () => setCur(list[i - 1].id) : undefined} />
      </main>}
  </>;
}

function Check({ project, item, decided, next, prev }: { project: Project; item: Row; decided: (id: number) => Promise<void>; next?: () => void; prev?: () => void }) {
  const { people, fail, say, me, ask } = useApp(), nav = useNavigate(), stage = useRef<StageRef>(null);
  const [turn, setTurn] = useState(1), doc = useDoc(item.id, { readOnly: true, looking: true, turn }), [pin, setPin] = useState<P | null>(null), [hidden, setHidden] = useState(false), [text, setText] = useState(""), [busy, setBusy] = useState(false), [note, setNote] = useState<number | null>(null);
  const w = doc.work, author = people.find((x) => x.id === w?.author_id), second = people.find((x) => x.id === item.second_id), voice = project.kind === "voice";
  const send = async (t: string, at?: P) => { const c = await api<Note>(`/items/${item.id}/comments`, { body: { text: t, ...(at ? { x: at[0], y: at[1] } : {}) } }); doc.setNotes([...(doc.work?.comments ?? []), c]); };
  const say2 = async (ok: boolean) => {
    if (busy || !w) return;
    if (item.status !== "review") return;
    if (!w.can_approve) return say("You labelled this file, so someone else checks it.");
    const open = w.comments.filter((c) => !c.resolved).length;
    if (!ok && !text.trim() && !open && !(await ask({ title: "Send it back without a comment?", body: `${author?.name ?? "The labeller"} will not know what to change.`, yes: "Send back" }))) return;
    setBusy(true);
    try { if (text.trim()) await send(text.trim()); await api(`/items/${item.id}/verdict`, { body: { ok } }); say(ok ? `${item.name} approved.` : `${item.name} sent back.`); await decided(item.id); } catch (e) { fail(e); setBusy(false); }
  };
  useKeys({ approve: () => void say2(true), [voice ? "v.reject" : "i.reject"]: () => void say2(false), next, prev, hide: () => setHidden(!hidden), cancel: () => { setPin(null); doc.setSel([]); }, "i.in": () => stage.current?.zoom(1.25), "i.out": () => stage.current?.zoom(0.8), "i.fit": () => stage.current?.fit() });
  const n = new Map<number | null, number>(), named = useMemo(() => doc.anns.map((a) => { const l = project.labels.find((x) => x.id === a.label_id), k = (n.get(a.label_id) ?? 0) + 1; n.set(a.label_id, k); return { a, l, name: a.kind === "tag" ? a.text || l?.name || "Tag" : `${l?.name ?? "No label"} ${k}` }; }), [doc.anns, project.labels]); // eslint-disable-line react-hooks/exhaustive-deps
  return <>
    <section className="mid-col">
      <div className="canvas">{w && !voice && <Stage ref={stage} item={item} src={file(item)} anns={doc.anns} labels={project.labels} project={project} sel={doc.sel} setSel={doc.setSel} hidden={hidden} notes={w.comments} activeNote={note} onNote={(x) => setNote(x.id)} onPin={setPin}>{(to) => pin && <NoteBox x={to(pin)[0]} y={to(pin)[1]} onClose={() => setPin(null)} onSave={async (t) => { try { await send(t, pin); setPin(null); } catch (e) { fail(e); } }} />}</Stage>}{w && voice && <Listen item={item} project={project} doc={doc} hidden={hidden} note={note} setNote={setNote} />}{!w && <div className="veil"><Loading /></div>}</div>
      <div className="card strip2"><button type="button" onClick={prev} disabled={!prev}><kbd className="key">D</kbd>Previous</button><button type="button" onClick={next} disabled={!next}><kbd className="key">F</kbd>Next</button><button type="button" onClick={() => setHidden(!hidden)}><kbd className="key">H</kbd>{hidden ? "Show labels" : "Hide labels"}</button><span className="grow" /><span className="f3">{voice ? "Press N to pin a comment at the playhead" : "Click the image to comment"}</span></div>
      <div className="card history"><h3>History</h3><ol>{(w?.events ?? []).slice(-5).map((e, i) => { const x = people.find((y) => y.id === e.user_id); return <li key={i}>{x && <Mascot theme={x.theme} size={40} />}<span><span className="med">{x?.name ?? "Someone"} {DID[e.kind] ?? e.kind}</span><br /><span className="f3 small">{ago(e.at)}</span></span></li>; })}</ol></div>
    </section>
    <aside className="card verdict">
      <div className="row">{author && <Mascot theme={author.theme} size={52} />}<div><h3>Labelled by {author?.name ?? "someone"}</h3><span className="f3 small">{w?.events.filter((e) => e.kind === "finished").map((e) => ago(e.at)).at(-1)}</span></div></div>
      {w?.second && <><Seg label="Whose labels" value={String(turn)} set={(v) => setTurn(Number(v))} options={[["1", author?.name ?? "First"], ["2", second?.name ?? "Second"]]} />{turn === 2 && <Btn look="line" size="sm" onClick={async () => { try { await api(`/items/${item.id}/use-second`, { method: "POST" }); setTurn(1); say(`${second?.name}’s labels are now the main ones.`); } catch (e) { fail(e); } }}>Use these instead</Btn>}</>}
      <hr /><h3>{plural(named.length, "label")}</h3><ul className="shapes" style={{ maxHeight: 220 }}>{named.map(({ a, l, name }) => <li key={a.uid} data-on={doc.sel.includes(a.uid)}><button type="button" onClick={() => { doc.setSel([a.uid]); stage.current?.focus(a.uid); }}><span className="outl" style={{ borderColor: l?.color ?? "#7A8594" }} /><span className="grow cut">{name}</span><span className="f3 num">{a.kind === "tag" ? "tag" : voice ? clock(a.data.a ?? a.data.t, true) : size(a)}</span></button></li>)}</ul>
      <hr />{w && !!w.comments.length && <Notes doc={doc} active={note} onPick={(x) => setNote(x.id)} />}
      {item.status !== "review" ? <p className="f2 small">This file is not waiting for review. You can compare the labels here.</p> : <>
      <label className="semi" htmlFor="yc">Your comment</label><textarea id="yc" maxLength={2000} className="input" dir="auto" rows={3} value={text} onChange={(e) => setText(e.target.value)} />
      <Btn size="big" full look={text.trim() || w?.comments.some((c) => !c.resolved) ? undefined : "line"} disabled={busy || !w?.can_approve} onClick={() => void say2(false)}>Send back{author ? ` to ${author.name}` : ""}</Btn>
      <Btn size="big" full look={text.trim() || w?.comments.some((c) => !c.resolved) ? "line" : undefined} disabled={busy || !w?.can_approve} onClick={() => void say2(true)}>Approve</Btn>
      <p className="f3 small" style={{ textAlign: "center" }}>{w && !w.can_approve ? "You labelled this file, so someone else checks it." : `Press ${voice ? "Shift X" : "X"} to send back, A to approve`}</p>
      </>}
      <hr /><div><button type="button" className="btn quiet" style={{ padding: 0, minHeight: 32 }} onClick={() => nav(`/p/${project.id}/f/${item.id}?status=review`)}>Fix it myself</button><p className="f2 small">Your change is saved under your name{author && author.id !== me.id ? `, and ${author.name} can see it` : ""}.</p></div>
    </aside>
  </>;
}

/** The recording being checked: listen, look, and pin comments to a moment. */
export function Listen({ item, project, doc, hidden, note, setNote, ghosts, look }: { item: Item; project: Project; doc: Doc; hidden: boolean; note: number | null; setNote: (n: number) => void; ghosts?: { ann: Ann; color?: string }[]; look?: { a: number; b: number } }) {
  const [ch, setCh] = useState<number | null>(null), [top, setTop] = useState(8000), [pin, setPin] = useState<number | null>(null), player = usePlayer(item, ch), line = useRef<LineRef>(null), { fail } = useApp(), type = project.voice_type ?? "speech";
  const rows = useMemo(() => rowsFor(type, doc.anns), [type, doc.anns]), curves = useCurves(item, ch, type === "health", project.pitch.join("-")), cur = doc.anns.find((a) => a.uid === doc.sel[0]), range = look ?? (cur && cur.data.b ? { a: cur.data.a, b: cur.data.b } : null);
  useEffect(() => { if (!look) return; const t = setTimeout(() => { line.current?.show(look.a, look.b); player.seek(look.a); }, 80); return () => clearTimeout(t); }, [look?.a, look?.b]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (cur && cur.kind !== "tag") { const a = cur.data.a ?? cur.data.t; line.current?.show(a, cur.data.b ?? a); if (!player.playing) player.seek(a); } }, [cur?.uid]); // eslint-disable-line react-hooks/exhaustive-deps
  useKeys({ "v.play": () => player.toggle(player.loop ? range : null), "v.playsel": () => (range ? player.play(range) : player.toggle()), "v.loop": () => player.setLoop(!player.loop), "v.back": () => player.seek(player.t() - 1), "v.fwd": () => player.seek(player.t() + 1), "v.in": () => line.current?.zoom(1.4), "v.out": () => line.current?.zoom(1 / 1.4), "v.fit": () => line.current?.fit(), comment: () => setPin(player.t()) });
  return <div className="listen"><div className="canvas line"><Timeline ref={line} item={item} anns={doc.anns} labels={project.labels} rows={rows} player={player} ch={ch} top={top} curves={curves} tall={type === "sounds" ? "freq" : undefined} sel={doc.sel} setSel={doc.setSel} hidden={hidden} ghosts={ghosts} notes={doc.work?.comments} activeNote={note} onNote={(n) => setNote(n.id)} />{pin !== null && <NoteBox x={140} y={90} title={`At ${stamp(pin, 1)}`} onClose={() => setPin(null)} onSave={async (t) => { try { const c = await api<Note>(`/items/${item.id}/comments`, { body: { text: t, t: pin } }); doc.setNotes([...(doc.work?.comments ?? []), c]); setPin(null); } catch (e) { fail(e); } }} />}</div>
    <PlayerBar item={item} player={player} range={range} thing={THING[type]} ch={ch} setCh={setCh} top={top} setTop={setTop} fit={() => line.current?.fit()} showTop={rows.includes("freq")} /></div>;
}
