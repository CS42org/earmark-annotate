import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { AiSettings, file, forget, NotConnected, Progress, SendDialog, SERVICE, useRun } from "../ai";
import type { AiPage, Mode, Service, Sug } from "../ai";
import { api, file as src, here, plural, thumb, yours } from "../api";
import type { Item, Label, Project } from "../api";
import { useDoc } from "../doc";
import type { Ann } from "../doc";
import { Crumb } from "../frame";
import { Stage } from "../image/Stage";
import type { StageRef } from "../image/Stage";
import { Key, keyOf, nice, useKeys } from "../keys";
import { Btn, Icon, Loading, Mascot, MeMenu, Problem, Top, useApp, useLoad, WaveThumb } from "../ui";
import { stamp } from "../voice/data";
import { Listen } from "./Review";
import { THING } from "./VoiceWork";

/** The labels a model disagrees with, one at a time. */
export function AiReview() {
  const pid = Number(useParams().pid), { me, say, fail } = useApp(), nav = useNavigate();
  const P = useLoad(() => api<Project>(`/projects/${pid}`), [pid]), A = useLoad(() => api<AiPage>(`/projects/${pid}/ai`), [pid]), [cur, setCur] = useState<number | null>(null), [ask, setAsk] = useState<Mode | "settings" | null>(null), [hidden, setHidden] = useState(false), [busy, setBusy] = useState(false), [ver, setVer] = useState(0);
  const p = P.data, a = A.data, reload = useCallback(async () => { forget(); await A.reload(); }, [A.reload]); // eslint-disable-line react-hooks/exhaustive-deps
  const run = useRun(a?.run?.state === "working" ? a.run : null, async (r) => {
    await reload();
    if (r.state === "failed") return say(r.error ?? "The model stopped.");
    if (r.bad) say(`${plural(r.bad, "file")} could not be checked. ${r.why ?? ""}`);
    else if (r.mode === "suggest" && r.done) say(`Suggestions are ready for ${plural(r.done, "file")}.`, ["Open them", () => nav(`/p/${pid}?status=suggested`)]);
    else if (r.mode === "review" && r.state === "done") say(`${plural(r.done, "file")} checked.`);
  });
  const list = a?.open ?? [], at = Math.max(0, list.findIndex((s) => s.id === cur)), s = list[at] as Sug | undefined, item = a?.items.find((i) => i.id === s?.item_id);
  useEffect(() => { if (s && cur === null) setCur(s.id); }, [s, cur]);
  const decide = async (use: boolean) => {
    if (!s || busy) return; setBusy(true); const next = list[at + 1] ?? list[at - 1];
    try {
      await (use ? api(`/suggestions/${s.id}/use`, { method: "POST" }) : api(`/suggestions/${s.id}`, { body: { state: "rejected" } }));
      setCur(next?.id ?? null); setVer((v) => v + 1);
      say(use ? "Changed." : "Kept as it was.", ["Undo", () => void (async () => { try { await api(`/suggestions/${s.id}/undo`, { method: "POST" }); await reload(); setCur(s.id); setVer((v) => v + 1); } catch (e) { fail(e); } })()]);
    } catch (e) { fail(e); }
    await reload(); setBusy(false);
  };
  const voice = p?.kind === "voice", stage = useRef<StageRef>(null), step = (n: number) => list[at + n] && setCur(list[at + n].id), rej = voice ? "v.reject" : "i.reject";
  useKeys({ approve: s ? () => void decide(true) : undefined, [rej]: s ? () => void decide(false) : undefined, next: list[at + 1] ? () => step(1) : undefined, prev: at > 0 ? () => step(-1) : undefined, hide: () => setHidden(!hidden), "i.in": () => stage.current?.zoom(1.25), "i.out": () => stage.current?.zoom(0.8), "i.fit": () => stage.current?.fit() });
  if (P.error || A.error) return <><Top /><Problem text={P.error || A.error} /></>;
  if (!p || !a) return <><Top /><Loading /></>;
  const what = file(p), working = run?.state === "working", can = (m: Mode) => !!a.service && !a.blocked && !a.cannot[m] && !working && !!p.labels.length, last = a.review, whys = [...new Set([a.blocked, ...(a.service ? [a.cannot.suggest, a.cannot.review] : [])].filter(Boolean))];
  return <>
    <header className="top work"><div className="left"><Link to={`/p/${pid}`} className="icon-btn" aria-label="Back to the library" style={{ marginLeft: -10 }}><Icon name="back" /></Link><strong className="cut semi" style={{ fontSize: 17 }}>{p.name}</strong><span className="f2" style={{ whiteSpace: "nowrap" }}>AI review</span></div><div className="mid">{list.length > 0 && <Crumb i={at} n={list.length} go={(k) => setCur(list[k].id)} />}</div><div className="right"><MeMenu /></div></header>
    <main className="review aip">
      <aside className="card queue">
        <h2>{list.length ? `${plural(list.length, "label")} to check` : "Nothing to check"}</h2>
        {working ? <Progress run={run!} /> : <p className="f2">{last && last.state !== "working" ? (list.length ? `The model checked ${plural(last.done, what)} and disagrees with these.` : `The model checked ${plural(last.done, what)}. Every answer is decided.`) : `A model can look at finished ${what}s and show the labels it disagrees with.`}</p>}
        <div className="qlist">{list.map((x) => { const i = a.items.find((y) => y.id === x.item_id)!; return <button type="button" key={x.id} aria-current={x.id === s?.id} onClick={() => setCur(x.id)}><Thumb i={i} voice={voice} /><span className="grow"><span className="med" style={{ display: "block" }}>{x.title}</span><span className="f3 small cut" style={{ display: "block" }}>{i.name}</span></span></button>; })}</div>
        {a.service && <div className="col" style={{ gap: 8 }}><Btn full look={list.length ? "line" : undefined} disabled={!can("review")} onClick={() => setAsk("review")}>Check finished {what}s</Btn><Btn full look="line" disabled={!can("suggest")} onClick={() => setAsk("suggest")}>Suggest labels for new {what}s</Btn>{a.counts.suggested > 0 && <Link className="link small" style={{ textAlign: "center" }} to={`/p/${pid}?status=suggested`}>{plural(a.counts.suggested, what)} with suggestions</Link>}</div>}
        {whys.map((w) => <p className="small f2" key={w} role="note">{w}</p>)}
        <div className="today" style={{ gap: 14 }}><div><h3>Before you send files</h3><p className="f2 small" style={{ marginTop: 4 }}>{a.service && !a.leaves ? `Nothing leaves ${here}. The model runs there.` : `${{ images: "Images leave", recordings: "Recordings leave", text: "Transcripts leave" }[a.sends]} ${yours} and go to the AI service you choose. You see the estimated cost first.`}</p></div>
          <div className="row"><div className="grow"><h3>{a.service ? `${SERVICE[a.service]} is connected` : "No AI service is connected"}</h3><p className="f2 small" style={{ marginTop: 4 }}>{a.service === "local" ? "The owner set it up for the team." : "Each person’s key is stored encrypted."}</p></div></div>{me.role === "owner" && <Btn look="quiet" size="sm" style={{ justifySelf: "start", marginLeft: -12 }} onClick={() => setAsk("settings")}>Who may send, and rules</Btn>}</div></aside>
      {s && item ? <Look key={`${item.id}-${ver}`} project={p} item={item} s={s} at={at} n={list.length} step={step} hidden={hidden} stage={stage}><Compare a={a} what={what} can={can("sample")} open={() => setAsk("sample")} /></Look> :
        <section className="mid-col"><div className="empty card" style={{ alignContent: "center" }}><Mascot theme={me.theme} size={120} /><h2>{!a.service ? "A second pair of eyes" : working ? "The model is looking" : last ? "All checked" : "Ready when you are"}</h2><p style={{ maxWidth: 440 }}>{!a.service ? `Connect an AI service, and it can suggest labels for new ${what}s and check the finished ones. You decide about every change.` : working ? "You can leave this page. The answers will be here when you come back." : last ? "You decided about everything the model found." : "Start with the small sample below. It shows how much you can trust this model."}</p>{!a.service && <NotConnected />}</div><Compare a={a} what={what} can={can("sample")} open={() => setAsk("sample")} /></section>}
      <aside className="card verdict">{s && item ? <>
        <h2 style={{ fontSize: 28 }}>{s.title}</h2>{s.reason && <p className="f2" dir="auto">{s.reason}</p>}<Change s={s} project={p} iid={item.id} ver={ver} />
        <Btn size="big" full disabled={busy} onClick={() => void decide(true)}>{s.kind === "remove" ? "Remove the label" : s.kind === "add" ? "Add the label" : "Use suggestion"}</Btn><Btn size="big" full look="line" disabled={busy} onClick={() => void decide(false)}>{s.kind === "add" ? "Leave it out" : "Keep mine"}</Btn>
        <p className="f3 small" style={{ textAlign: "center" }}>Press {nice(keyOf("approve", me.keys)).join(" ")} to use it, {nice(keyOf(rej, me.keys)).join(" ")} to keep yours</p><hr /><p className="f2 small">Nothing changes until you choose. Every decision can be undone.</p><Link className="link small" to={`/p/${pid}/f/${item.id}`}>Open the {what} and fix it myself</Link><hr /></> : <p className="f2">Nothing changes until you choose. Every decision can be undone.</p>}
        <h3>Works with</h3><ul className="works">{(Object.keys(SERVICE) as Service[]).map((k) => <li key={k}><span className="grow">{SERVICE[k]}</span>{a.service === k && <span className="ready small"><Icon name="check" size={18} w={2.6} />In use</span>}</li>)}</ul><Link className="btn line sm" to="/ai">AI connections</Link></aside>
    </main>
    {ask === "settings" ? <AiSettings project={p} page={a} onClose={() => setAsk(null)} done={reload} /> : ask && <SendDialog project={p} mode={ask} page={a} onClose={() => setAsk(null)} onStart={() => void reload()} />}
  </>;
}
const Thumb = ({ i, voice }: { i: Item; voice: boolean }) => (voice ? <span className="pic wave" style={{ width: 84, height: 54 }}><WaveThumb peaks={i.peaks} /></span> : <img className="pic" alt="" loading="lazy" src={thumb(i)} style={{ width: 84, height: 54 }} />);

function Compare({ a, what, can, open }: { a: AiPage; what: string; can: boolean; open: () => void }) {
  const m = a.sample;
  return <div className="card compare"><div className="grow"><h3>Label first, then compare</h3><p className="f2 small" style={{ marginTop: 4 }}>People tend to copy an AI’s answers when they see them first. So you label a small sample on your own, and the app shows how often you and the model agree.</p>{a.service && <div className="row wrap" style={{ marginTop: 10 }}><Btn look="line" size="sm" disabled={!can || !a.counts.own} onClick={open}>{m ? "Compare again" : "Compare"}</Btn>{a.cannot.sample ? <span className="f3 small">This model cannot do it here.</span> : !a.counts.own && <span className="f3 small">Finish about 20 {what}s yourself first.</span>}</div>}</div>
    {m && <div className="score"><b className="num">{m.agreed} of {m.files}</b><span className="f2 small">sample {what}s where you agreed</span><span className="f3 small">{m.same} of {plural(m.all, "label")}, {SERVICE[m.service]}</span></div>}</div>;
}

const chip = (l?: Label) => <span className="lpill still"><i className="dot" style={{ background: l?.color ?? "#7A8594" }} />{l?.name ?? "No label"}</span>;
/** The change in words, where the picture alone does not show it. */
function Change({ s, project, iid, ver }: { s: Sug; project: Project; iid: number; ver: number }) {
  const W = useLoad(() => api<{ anns: Ann[] }>(`/items/${iid}/work`, { params: { turn: 1, looking: true } }), [iid, ver]), old = W.data?.anns.find((x) => x.uid === s.target), l = (id?: number | null) => project.labels.find((x) => x.id === id), t = (d: Ann["data"]) => `${stamp(d.a, 1)} to ${stamp(d.b, 1)}`;
  if (s.kind === "relabel") return <div className="row wrap change">{chip(l(old?.label_id))}<Icon name="next" size={18} />{chip(l(s.ann.label_id))}</div>;
  if (s.kind === "add") return <div className="row wrap change">{chip(l(s.ann.label_id))}{s.ann.kind === "seg" && <span className="f2 num">{t(s.ann.data)}</span>}{s.ann.text && <p dir="auto" className="sub" style={{ width: "100%" }}>{s.ann.text}</p>}</div>;
  if (s.kind === "change" && old && s.ann.kind === "seg") return s.ann.text !== old.text ? <div className="col change" style={{ gap: 8 }}><div className="sub"><span className="f3 small">Yours</span><p dir="auto">{old.text}</p></div><div className="sub"><span className="f3 small">Suggested</span><p dir="auto">{s.ann.text}</p></div></div> : <dl className="facts change"><div><dt>Yours</dt><dd className="num">{t(old.data)}</dd></div><div><dt>Suggested</dt><dd className="num">{t(s.ann.data)}</dd></div></dl>;
  return null;
}

/** The file with the label in question, and the suggestion as a dashed shape. */
function Look({ project, item, s, at, n, step, hidden, stage, children }: { project: Project; item: Item; s: Sug; at: number; n: number; step: (n: number) => void; hidden: boolean; stage: React.RefObject<StageRef | null>; children: React.ReactNode }) {
  const { me } = useApp(), doc = useDoc(item.id, { readOnly: true, looking: true, turn: 1 }), [note, setNote] = useState<number | null>(null), voice = project.kind === "voice", thing = voice ? THING[project.voice_type ?? "speech"] : "box", old = doc.anns.find((a) => a.uid === s.target);
  const ghosts = useMemo(() => ((s.kind === "add" || (s.kind === "change" && !(old && old.text !== s.ann.text))) && s.ann.kind !== "tag" ? [{ ann: { ...s.ann, uid: `s${s.id}`, source: "ai" } as Ann, color: project.labels.find((l) => l.id === s.ann.label_id)?.color }] : []), [s, project.labels, old]);
  useEffect(() => { if (!doc.work) return; doc.setSel(s.target ? [s.target] : []); if (s.target) stage.current?.focus(s.target); }, [doc.work, s.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const look = s.ann.kind === "seg" ? { a: Math.min(s.ann.data.a, old?.data.a ?? Infinity), b: Math.max(s.ann.data.b, old?.data.b ?? 0) } : undefined;
  return <section className="mid-col">
    <div className="canvas">{!doc.work ? <div className="veil"><Loading /></div> : voice ? <Listen item={item} project={project} doc={doc} hidden={hidden} note={note} setNote={setNote} ghosts={ghosts} look={look} /> : <Stage ref={stage} item={item} src={src(item)} anns={doc.anns} labels={project.labels} project={project} sel={doc.sel} setSel={doc.setSel} hidden={hidden} ghosts={ghosts} notes={doc.work.comments} activeNote={note} onNote={(x) => setNote(x.id)} />}</div>
    <div className="card strip2"><button type="button" onClick={() => step(-1)} disabled={!at}><Key k={keyOf("prev", me.keys)} />Previous</button><button type="button" onClick={() => step(1)} disabled={at + 1 >= n}><Key k={keyOf("next", me.keys)} />Next</button><span className="grow" />{s.kind !== "add" && <span className="legend">Your {thing}<i /></span>}{!!ghosts.length && <span className="legend">Suggested {thing}<i className="dash" /></span>}</div>
    {children}
  </section>;
}
