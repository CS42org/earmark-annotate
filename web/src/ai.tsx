import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { api, here, plural } from "./api";
import type { Item, Project } from "./api";
import { flushAll, newUid } from "./doc";
import type { Ann, Doc } from "./doc";
import { bounds } from "./image/geo";
import { Key, keyOf, useKeys } from "./keys";
import { Bar, Btn, Dialog, Field, Icon, Loading, Seg, Toggle, useApp } from "./ui";

export type Service = "claude" | "openai" | "gemini" | "local";
export type Mode = "suggest" | "review" | "sample";
export const SERVICE: Record<Service, string> = { claude: "Claude", openai: "OpenAI", gemini: "Gemini", get local() { return `A model on ${here}`; } };
export type Sug = { id: number; item_id: number; kind: "add" | "change" | "relabel" | "remove"; target: string | null; title: string; reason: string; state: "open" | "accepted" | "rejected"; ann: Pick<Ann, "kind" | "label_id" | "data" | "text"> };
export type Run = { id: number; mode: Mode; service: Service; model: string; state: "working" | "done" | "stopped" | "failed"; total: number; finished: number; error: string | null; at: string; user_id: number | null; cost: number | null; done: number; bad: number; why: string | null };
export type Who = "none" | "owner" | "team";
export type AiPage = { who: Who; rules: string; blocked: string | null; service: Service | null; leaves: boolean; sends: "images" | "recordings" | "text"; cannot: Partial<Record<Mode, string | null>>; open: Sug[]; items: Item[]; run: Run | null; review: Run | null; sample: { files: number; agreed: number; same: number; all: number; model: string; service: Service; at: string } | null; counts: { empty: number; finished: number; own: number; suggested: number } };
type Plan = { files: number; service: Service; name: string; model: string; leaves: boolean; sends: AiPage["sends"]; low: number | null; high: number | null; note: string; prices: string };

const usd = (n: number) => (n < 0.01 ? "less than $0.01" : n < 100 ? `$${n.toFixed(2)}` : `$${Math.round(n).toLocaleString()}`);
/** A cost in words. The app says "about", because nobody knows the length of an answer before it is written. */
export const cost = (low: number | null, high = low) => (low === null || high === null ? "The app does not know this model’s price" : high === 0 ? "Free" : usd(low) === usd(high) ? (high < 0.01 ? "Less than $0.01" : `About ${usd(high)}`) : low < 0.01 ? `Up to about ${usd(high)}` : `About ${usd(low)} to ${usd(high)}`);
export const file = (p: { kind: string }) => (p.kind === "image" ? "image" : "recording");

/** What this person may do with AI in a project. Kept for a minute, so that moving between files asks only once. */
const kept = new Map<string, { at: number; page: Promise<AiPage> }>();
export const forget = () => kept.clear();
export function brief(pid: number, me: number, fresh = false): Promise<AiPage> {
  const k = `${pid}/${me}`, had = kept.get(k);
  if (had && !fresh && Date.now() - had.at < 60_000) return had.page;
  const page = api<AiPage>(`/projects/${pid}/ai`); kept.set(k, { at: Date.now(), page }); page.catch(() => kept.delete(k));
  return page;
}

/** Follows a run until it ends. */
export function useRun(start: Run | null | undefined, done: (r: Run) => void): Run | null {
  const [run, set] = useState<Run | null>(start ?? null), end = useRef(done); end.current = done;
  useEffect(() => { set(start ?? null); }, [start]);
  const id = run?.state === "working" ? run.id : 0;
  useEffect(() => {
    if (!id) return; let on = true, t = 0;
    const look = async () => { try { const r = await api<Run>(`/ai/runs/${id}`, { background: true }); if (!on) return; set(r); if (r.state !== "working") return end.current(r); } catch { /* the next look may work */ } if (on) t = window.setTimeout(look, 700); };
    t = window.setTimeout(look, 300); return () => { on = false; clearTimeout(t); };
  }, [id]);
  return run;
}
const DOING: Record<Mode, string> = { suggest: "Suggesting labels", review: "Checking labels", sample: "Comparing" };
export function Progress({ run }: { run: Run }) {
  const { fail } = useApp(), [busy, setBusy] = useState(false);
  return <div className="col" style={{ gap: 8 }}><div className="row"><span className="grow med" role="status">{DOING[run.mode]}, {run.finished.toLocaleString()} of {run.total.toLocaleString()}</span><Btn look="line" size="sm" disabled={busy} onClick={async () => { setBusy(true); try { await api(`/ai/runs/${run.id}/stop`, { method: "POST" }); } catch (e) { fail(e); setBusy(false); } }}>{busy ? "Stopping…" : "Stop"}</Btn></div><Bar value={run.finished / (run.total || 1)} label={DOING[run.mode]} /></div>;
}

const TITLE: Record<Mode, string> = { suggest: "Suggest labels", review: "Check labels", sample: "Compare with a small sample" };
const SAMPLE = [10, 20, 50];
/** Shows what will be sent, where, and about what it costs. Nothing leaves before the button is pressed. */
export function SendDialog({ project, mode, page, items, onClose, onStart }: { project: Project; mode: Mode; page: AiPage; items?: number[]; onClose: () => void; onStart: (r: Run) => void }) {
  const { fail, me } = useApp(), [limit, setLimit] = useState(mode === "sample" ? 20 : 0), [again, setAgain] = useState(false), [all, setAll] = useState(0), [plan, setPlan] = useState<Plan | null>(null), [error, setError] = useState(""), [busy, setBusy] = useState(false), [quiet, setQuiet] = useState(false), what = file(project);
  useEffect(() => {
    let on = true; setPlan(null);
    api<Plan>(`/projects/${project.id}/ai/plan`, { body: { mode, items, again, limit: limit || undefined } }).then((p) => { if (on) { setPlan(p); if (!limit) setAll(p.files); } }).catch((e) => on && setError((e as Error).message));
    return () => { on = false; };
  }, [limit, again]); // eslint-disable-line react-hooks/exhaustive-deps
  const start = async () => { setBusy(true); try { if (quiet && plan) trust(me.id, project.id, plan.service); onStart(await api<Run>(`/projects/${project.id}/ai/runs`, { body: { mode, items, again, limit: limit || undefined } })); onClose(); } catch (e) { fail(e); setBusy(false); } };
  const some = [10, 100, 1000].filter((n) => n < all), n = plan?.files ?? 0;
  return <Dialog title={TITLE[mode]} onClose={onClose}>
    {error ? <p className="f2" role="alert">{error}</p> : <>
      {mode === "sample" ? <p className="f2">The model labels {what}s you already finished, without seeing your labels. Then the app counts how often you agree.</p> : mode === "suggest" ? <p className="f2">{items ? "The model suggests labels for this file." : `The model suggests labels for ${what}s that have none.`} You accept or refuse each one.</p> : <p className="f2">The model looks at finished {what}s and lists the labels it disagrees with. It changes nothing.</p>}
      {mode === "sample" ? <div className="col" style={{ gap: 6 }}><span className="semi small">How many {what}s</span><Seg label={`How many ${what}s`} value={String(limit)} set={(v) => setLimit(Number(v))} options={SAMPLE.map((x) => [String(x), String(x)])} /></div>
        : !!some.length && !items && <div className="col" style={{ gap: 6 }}><span className="semi small">How many {what}s</span><Seg label={`How many ${what}s`} value={String(limit)} set={(v) => setLimit(Number(v))} options={[...some.map((x) => [String(x), `First ${x.toLocaleString()}`] as [string, string]), ["0", `All ${all.toLocaleString()}`]]} /></div>}
      {!plan ? <Loading /> : !n ? <p className="med" role="status">{mode === "review" ? (page.counts.finished ? `Every finished ${what} was already checked.` : `There are no finished ${what}s with labels yet.`) : mode === "sample" ? `Finish a few ${what}s with your own labels first. Around 20 is a good start.` : `Every ${what} already has labels or suggestions.`}</p> :
        <dl className="facts"><div><dt>{plan.leaves ? "What is sent" : "What is used"}</dt><dd>{plan.sends === "text" ? `The transcripts of ${plural(n, what)}, not the sound` : `${plural(n, what)}, and the names of your labels`}</dd></div><div><dt>Where</dt><dd>{plan.leaves ? (plan.service === "local" ? "A model on another computer" : plan.name) : `It stays on ${here}`}<span className="f3 small" style={{ display: "block" }}>{plan.model}</span></dd></div><div><dt>Cost</dt><dd>{cost(plan.low, plan.high)}{plan.high ? <span className="f3 small" style={{ display: "block" }}>An estimate, with prices from {plan.prices}. {plan.name} bills your own account.</span> : plan.high === null && <span className="f3 small" style={{ display: "block" }}>Look at {plan.name}’s own price page first.</span>}</dd></div></dl>}
      {plan && !!n && plan.leaves && plan.note && <p className="f2 small">{plan.note}</p>}
      {mode === "review" && plan && !n && !!page.counts.finished && <label className="row"><span className="grow med">Check them again</span><Toggle on={again} set={setAgain} label="Check them again" /></label>}
      {mode === "suggest" && !items && !page.sample && !!n && <p className="tipbox small">People tend to copy an AI’s answers when they see them first. To know how much you can trust this model, label about 20 {what}s yourself and compare first.</p>}
      {items && plan?.leaves && <label className="row"><span className="grow"><span className="med">Do not ask again for single files</span><span className="f3 small" style={{ display: "block" }}>Until you close this window</span></span><Toggle on={quiet} set={setQuiet} label="Do not ask again for single files" /></label>}
    </>}
    <footer><Btn look="line" onClick={onClose}>{error || (plan && !n && !again) ? "Close" : "Cancel"}</Btn>{!error && <Btn disabled={busy || !n} onClick={() => void start()}>{plan && !plan.leaves ? "Start" : n ? (plan!.sends === "text" ? `Send ${n === 1 ? "the transcript" : `${n.toLocaleString()} transcripts`}` : `Send ${plural(n, what)}`) : "Send"}</Btn>}</footer>
  </Dialog>;
}
const okKey = (me: number, pid: number, s: string) => `apm-ai-ok-${me}-${pid}-${s}`;
const trust = (me: number, pid: number, s: string) => sessionStorage.setItem(okKey(me, pid, s), "1");

const WHO: [Who, string, string][] = [["owner", "Only the owner", "Nobody else can send files away"], ["team", "Everyone in the team", "Each person uses their own key"], ["none", "Nobody", "Files never leave through the app"]];
/** Who may send files, and the project's own rules for the model. */
export function AiSettings({ project, page, onClose, done }: { project: Project; page: AiPage; onClose: () => void; done: () => Promise<void> }) {
  const { fail } = useApp(), [who, setWho] = useState(page.who), [rules, setRules] = useState(page.rules), what = file(project);
  return <Dialog title="AI in this project" onClose={onClose}>
    <div className="col" style={{ gap: 8 }}><span className="semi">Who may send {what}s to an AI service</span><div role="radiogroup" aria-label={`Who may send ${what}s`} className="col" style={{ gap: 8 }}>{WHO.map(([k, n, d]) => <button type="button" role="radio" className="choice" key={k} aria-checked={who === k} onClick={() => setWho(k)}><span className="grow"><span className="semi" style={{ display: "block" }}>{n}</span><span className="f2 small">{d}</span></span></button>)}</div><p className="f3 small">A model on {here} sends nothing away, so everyone may use it.</p></div>
    <Field label="Your rules for the model" hint="They are sent with every question."><textarea className="input" dir="auto" rows={4} maxLength={4000} placeholder={project.kind === "image" ? "Label a cat even when only its tail shows. Do not label pictures of cats." : "Mark a laugh as part of the speech, not as a separate part."} value={rules} onChange={(e) => setRules(e.target.value)} /></Field>
    <footer><Btn look="line" onClick={onClose}>Cancel</Btn><Btn onClick={async () => { try { await api(`/projects/${project.id}/ai`, { method: "PATCH", body: { who, rules } }); forget(); await done(); onClose(); } catch (e) { fail(e); } }}>Save</Btn></footer>
  </Dialog>;
}

// ---- suggestions while labelling
const covers = (a: Ann, s: Sug["ann"]) => { // whether a label is already where the suggestion is
  if (a.label_id !== s.label_id) return false;
  if (s.kind === "seg") { if (a.kind !== "seg" && a.kind !== "freq") return false; const o = Math.min(a.data.b, s.data.b) - Math.max(a.data.a, s.data.a); return o > 0.5 * (Math.max(a.data.b, s.data.b) - Math.min(a.data.a, s.data.a)); }
  if (!["box", "poly", "mask"].includes(a.kind)) return false;
  const [x, y, w, h] = bounds(a), d = s.data, i = Math.max(0, Math.min(x + w, d.x + d.w) - Math.max(x, d.x)) * Math.max(0, Math.min(y + h, d.y + d.h) - Math.max(y, d.y)); return i > 0.5 * (w * h + d.w * d.h - i);
};
export type Helper = { list: Sug[]; at: number; cur?: Sug; go: (n: number) => void; use: (s?: Sug) => void; useAll: () => void; refuse: () => void; back?: () => void; ask?: () => void; busy: boolean; why?: string; ghosts: { ann: Ann; color?: string; dim?: boolean }[]; dialog: React.ReactNode };

/** Suggested labels for the open file: shows them, and turns the ones a person accepts into labels. Undo opens a suggestion again. */
export function useHelper(project: Project, item: Item, doc: Doc, keyId: "i.reject" | "v.reject", used?: (a: Ann[]) => void): Helper {
  const { me, fail, say } = useApp(), [all, setAll] = useState<Sug[]>([]), [i, setI] = useState(0), [run, setRun] = useState<Run | null>(null), [page, setPage] = useState<AiPage | null>(null), [open, setOpen] = useState(false), [starting, setStarting] = useState(false), [refused, setRefused] = useState<number[]>([]);
  const taken = useRef(new Map<string, { id: number; on: boolean }>()), now = useRef(item.id); now.current = item.id;
  const ready = doc.work?.item.id === item.id, first = ready && doc.work!.turn === 1, clip = project.voice_type === "clip";
  const load = async () => { const id = item.id, l = await api<Sug[]>(`/items/${id}/suggestions`); if (now.current === id) { setAll(l); setI(0); } return l; };
  useEffect(() => { setAll([]); setRun(null); setRefused([]); taken.current.clear(); void load().catch(() => {}); void brief(project.id, me.id).then((p) => now.current === item.id && setPage(p)).catch(() => {}); }, [item.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const mark = (id: number, state: Sug["state"]) => api(`/suggestions/${id}`, { body: { state }, background: true }).catch(fail);
  const list = useMemo(() => (first ? all.filter((s) => s.state === "open" && !(clip ? doc.anns.some((a) => a.kind === "tag" && a.label_id !== null) : doc.anns.some((a) => covers(a, s.ann)))) : []), [all, first, clip, doc.anns]);
  const at = Math.min(i, Math.max(0, list.length - 1)), cur = list[at] as Sug | undefined;

  // an undone or redone acceptance opens or closes its suggestion
  useEffect(() => {
    if (!ready) return;
    for (const [uid, t] of taken.current) {
      const here = doc.anns.some((a) => a.uid === uid);
      if (here === t.on || (!here && !doc.redo)) continue; // deleted by hand: the decision stays
      t.on = here; const state = here ? "accepted" : "open"; setAll((l) => l.map((s) => (s.id === t.id ? { ...s, state } : s))); void mark(t.id, state);
    }
  }, [doc.anns]); // eslint-disable-line react-hooks/exhaustive-deps

  const accept = (l: Sug[]) => {
    if (!l.length) return;
    const made = l.map((s): Ann => ({ ...s.ann, uid: newUid(), source: "ai" }));
    made.forEach((a, k) => taken.current.set(a.uid, { id: l[k].id, on: true }));
    const ids = l.map((s) => s.id); setAll((x) => x.map((s) => (ids.includes(s.id) ? { ...s, state: "accepted" } : s))); ids.forEach((id) => void mark(id, "accepted"));
    if (clip) doc.commit([...doc.anns.filter((a) => a.kind !== "tag" || a.label_id === null), ...made]); else doc.add(...made);
    used?.(made);
  };
  const refuse = () => { if (!cur) return; setAll((x) => x.map((s) => (s.id === cur.id ? { ...s, state: "rejected" } : s))); setRefused([...refused, cur.id]); void mark(cur.id, "rejected"); };
  const back = () => { const id = refused.at(-1)!; setRefused(refused.slice(0, -1)); setAll((x) => x.map((s) => (s.id === id ? { ...s, state: "open" } : s))); void mark(id, "open"); };

  const live = useRun(run, async (r) => {
    setRun(null); if (r.state === "failed" || r.bad) return say(r.error ?? r.why ?? "The model could not answer.");
    if (r.state === "stopped") return; // the person stopped it
    try { const l = await load(); if (!l.length) say("The model found nothing new here."); } catch (e) { fail(e); }
  });
  const send = async () => { try { await flushAll(); setRun(await api<Run>(`/projects/${project.id}/ai/runs`, { body: { mode: "suggest", items: [item.id] } })); } catch (e) { fail(e); } setStarting(false); };
  const ask = () => { setStarting(true); if (page && (!page.leaves || sessionStorage.getItem(okKey(me.id, project.id, page.service!)))) void send(); else void flushAll().then(() => { setStarting(false); setOpen(true); }); };
  const can = first && !!page?.service && !page.blocked && !page.cannot.suggest && !!project.labels.length;
  useKeys({ approve: cur ? () => accept([cur]) : undefined, [keyId]: cur ? refuse : undefined });
  const ghosts = useMemo(() => list.filter((s) => s.ann.kind !== "tag").map((s) => ({ ann: { ...s.ann, uid: `s${s.id}`, source: "ai" } as Ann, color: project.labels.find((l) => l.id === s.ann.label_id)?.color, dim: s.id !== cur?.id })), [list, cur?.id, project.labels]);
  return { list, at, cur, go: (n) => setI((at + n + list.length) % list.length), use: (s) => accept(s ? [s] : cur ? [cur] : []), useAll: () => accept(list), refuse, back: refused.length ? back : undefined, ask: can ? ask : undefined, busy: starting || live?.state === "working", ghosts,
    dialog: open && page && <SendDialog project={project} mode="suggest" page={page} items={[item.id]} onClose={() => setOpen(false)} onStart={setRun} /> };
}

/** The card at the top of the side panel. */
export function HelperCard({ h, project, keyId, show }: { h: Helper; project: Project; keyId: "i.reject" | "v.reject"; show?: (s: Sug) => void }) {
  const { me } = useApp(), s = h.cur, l = project.labels.find((x) => x.id === s?.ann.label_id);
  if (!s) return <>{(h.ask || h.back) && <div className="row askrow">{h.ask && <Btn look="line" size="sm" disabled={h.busy} onClick={h.ask}><Icon name="smart" size={18} />{h.busy ? "The model is looking…" : "Suggest labels"}</Btn>}{h.back && <button type="button" className="link small" onClick={h.back}>Bring back the last one</button>}</div>}{h.dialog}</>;
  return <section className="helper" aria-label="Suggested labels"><div className="row"><Icon name="smart" size={20} /><strong className="semi grow">{h.list.length} suggested</strong>{h.list.length > 1 && <span className="row num small" style={{ gap: 0 }}><button type="button" className="icon-btn" aria-label="Previous suggestion" onClick={() => h.go(-1)}><Icon name="back" size={18} /></button>{h.at + 1} of {h.list.length}<button type="button" className="icon-btn" aria-label="Next suggestion" onClick={() => h.go(1)}><Icon name="next" size={18} /></button></span>}</div>
    <button type="button" className="what" disabled={!show || s.ann.kind === "tag"} onClick={() => show?.(s)}><span className="outl" style={{ borderColor: l?.color ?? "#7A8594", borderStyle: "dashed" }} /><span className="grow"><span className="med" style={{ display: "block" }}>{l?.name ?? "No label"}</span>{s.ann.text && <span className="f2 small" dir="auto" style={{ display: "block" }}>{s.ann.text}</span>}</span></button>
    <div className="row"><Btn size="sm" className="grow" onClick={() => h.use()}>Use it <Key k={keyOf("approve", me.keys)} /></Btn><Btn size="sm" look="line" className="grow" onClick={h.refuse}>Not this <Key k={keyOf(keyId, me.keys)} /></Btn></div>
    <div className="row small" style={{ gap: 16 }}>{h.list.length > 1 && <button type="button" className="link" onClick={h.useAll}>Use all {h.list.length}</button>}{h.back && <button type="button" className="link" onClick={h.back}>Bring back the last one</button>}<span className="f3 grow" style={{ textAlign: "right" }}>Done drops the rest</span></div>{h.dialog}</section>;
}
export const NotConnected = ({ children }: { children?: React.ReactNode }) => <Link className="btn" to="/ai">{children ?? "Connect an AI service"}</Link>;
