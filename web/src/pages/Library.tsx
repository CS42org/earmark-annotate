import { useCallback, useEffect, useRef, useState } from "react";
import type { MouseEvent } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { api, clock, plural, STATUS, thumb, VOICE } from "../api";
import type { Item, Label, Project, Status } from "../api";
import { sendFiles, typing } from "../lib";
import type { Pick, Sent } from "../lib";
import { Bar, Btn, Dialog, Field, Icon, Loading, Mascot, Menu, MenuItem, Problem, Toggle, Top, useApp, useLoad, WaveThumb } from "../ui";
import { brief } from "../ai";
import { flushAll } from "../doc";
import { ExportDialog, ImportDone } from "./Share";
import type { Imported } from "./Share";
import { DropZone, Skipped } from "./NewProject";
import { EditLabels } from "./ProjectDialogs";

export const DOT: Record<Status, string> = { todo: "var(--f3)", progress: "var(--ac)", review: "var(--warn)", done: "var(--ok)" };
const PAGE = 120;

type GP = { on: boolean; label: string; n?: number; set: () => void; drop?: (ids: number[]) => void };
function G({ on, label, n, set, drop }: GP) {
  const [over, setOver] = useState(false);
  return <button type="button" className={"g" + (over ? " over" : "")} aria-current={on} onClick={set}
    onDragOver={drop && ((e) => { if (e.dataTransfer.types.includes("apm/files")) { e.preventDefault(); setOver(true); } })} onDragLeave={() => setOver(false)}
    onDrop={drop && ((e) => { e.preventDefault(); setOver(false); const ids = JSON.parse(e.dataTransfer.getData("apm/files") || "[]"); if (ids.length) drop(ids); })}><span className="grow cut">{label}</span>{n !== undefined && <span className="n num">{n.toLocaleString()}</span>}</button>;
}

export function Library() {
  const pid = Number(useParams().pid), { me, people, fail, say, ask } = useApp(), nav = useNavigate();
  const [qs, setQs] = useSearchParams();
  const { data: p, error, reload } = useLoad(() => api<Project>(`/projects/${pid}`), [pid]);
  const f = { group: qs.get("group") ?? "", status: qs.get("status") ?? "", label: qs.get("label") ?? "", q: qs.get("q") ?? "", mine: qs.get("mine") ?? "" };
  const key = JSON.stringify([pid, f]);
  const [items, setItems] = useState<Item[]>([]), [total, setTotal] = useState<number | null>(null), [sel, setSel] = useState<Set<number>>(new Set());
  const [dlg, setDlg] = useState<"" | "add" | "labels" | "settings" | "export">(""), [q, setQ] = useState(f.q);
  const loc = useLocation(), [imported, setImported] = useState<Imported | null>((loc.state as { imported?: Imported } | null)?.imported ?? null);
  const seq = useRef(0), anchor = useRef<number | null>(null), more = useRef<HTMLDivElement>(null), busy = useRef(false);
  const own = me.role === "owner", image = p?.kind !== "voice";

  const load = useCallback(async (offset: number) => {
    const n = offset ? seq.current : ++seq.current;
    busy.current = true;
    try {
      const r = await api<{ total: number; items: Item[] }>(`/projects/${pid}/items`, { params: { ...f, offset, limit: PAGE } });
      if (n === seq.current) { setItems((x) => (offset ? [...x, ...r.items.filter((i) => !x.some((y) => y.id === i.id))] : r.items)); setTotal(r.total); }
    } catch (e) { fail(e); }
    busy.current = false;
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { void flushAll().then(() => load(0)); setSel(new Set()); }, [load]);
  useEffect(() => {
    const el = more.current; if (!el) return;
    const o = new IntersectionObserver((e) => { if (e[0].isIntersecting && !busy.current && total !== null && items.length < total) void load(items.length); }, { rootMargin: "900px" });
    o.observe(el); return () => o.disconnect();
  }, [items.length, total, load]);
  useEffect(() => { if (q === f.q) return; const t = setTimeout(() => go({ q }), 250); return () => clearTimeout(t); }, [q]); // eslint-disable-line react-hooks/exhaustive-deps

  const [suggested, setSuggested] = useState(0);
  useEffect(() => { void brief(pid, me.id, true).then((x) => setSuggested(x.counts.suggested)).catch(() => {}); }, [pid, me.id]);
  const go = (d: Partial<typeof f>) => { const n = new URLSearchParams(); for (const [k, v] of Object.entries({ ...f, ...d })) if (v) n.set(k, v); setQs(n, { replace: true }); };
  const again = async () => { await Promise.all([reload(), load(0)]); };
  const open = (id: number) => nav(`/p/${pid}/f/${id}${qs.size ? "?" + qs : ""}`);
  const act = async (body: object, done: string) => { try { await api(`/projects/${pid}/bulk`, { body: { ids: [...sel], ...body } }); setSel(new Set()); await again(); say(done); } catch (e) { fail(e); } };
  const move = async (ids: number[], g: { id: number; name: string }) => { try { await api(`/projects/${pid}/bulk`, { body: { ids, group_id: g.id } }); setSel(new Set()); await again(); say(`Moved ${plural(ids.length, "file")} to ${g.name}.`); } catch (e) { fail(e); } };
  const selectAll = async () => { try { setSel(new Set(await api<number[]>(`/projects/${pid}/order`, { params: f }))); } catch (e) { fail(e); } };
  const toggle = (id: number, e?: { shiftKey: boolean }) => {
    const s = new Set(sel);
    if (e?.shiftKey && anchor.current !== null) { const a = items.findIndex((i) => i.id === anchor.current), b = items.findIndex((i) => i.id === id); items.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((i) => s.add(i.id)); } else { if (s.has(id)) s.delete(id); else s.add(id); anchor.current = id; }
    setSel(s);
  };
  const next = async () => {
    const order = async (status: string) => (await api<number[]>(`/projects/${pid}/order`, { params: { status, mine: me.role !== "annotator" ? "" : "1", group: f.group } }))[0];
    try { const id = (await order("progress")) ?? (await order("todo")); if (id) open(id); else say("Everything here is labelled."); } catch (e) { fail(e); }
  };
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (typing(e) || document.querySelector("dialog[open]")) return;
      if (e.key === "/") { e.preventDefault(); document.getElementById("find")?.focus(); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") { e.preventDefault(); void selectAll(); }
      else if (e.key === "Escape") setSel(new Set());
      else if (e.key.startsWith("Arrow") && (document.activeElement as HTMLElement)?.dataset.file) {
        const all = [...document.querySelectorAll<HTMLElement>("[data-file]")], i = all.indexOf(document.activeElement as HTMLElement);
        const cols = Math.max(1, all.filter((x) => x.offsetTop === all[0].offsetTop).length);
        const t = all[i + ({ ArrowRight: 1, ArrowLeft: -1, ArrowDown: cols, ArrowUp: -cols }[e.key] ?? 0)];
        if (t) { e.preventDefault(); t.focus(); }
      } else if (e.key === " " && (document.activeElement as HTMLElement)?.dataset.file) { e.preventDefault(); toggle(Number((document.activeElement as HTMLElement).dataset.file)); }
    };
    window.addEventListener("keydown", h); return () => window.removeEventListener("keydown", h);
  });

  if (error) return <><Top /><Problem text={error} /></>;
  if (!p) return <><Top /><Loading /></>;
  const c = p.counts;
  const newGroup = async () => { const r = await promptName("New group"); if (r) try { await api(`/projects/${pid}/groups`, { body: { name: r } }); await reload(); } catch (e) { fail(e); } };
  return (
    <>
      <Top>{me.role === "annotator" && <Link className="btn quiet" to={`/p/${pid}/ai`}>AI</Link>}{me.role !== "annotator" && <span className="row wide-only" style={{ gap: 4 }}><Link className="btn quiet" to={`/p/${pid}/review`}>Review{c.review ? <span className="pill num" style={{ minHeight: 24, padding: "0 9px" }}>{c.review}</span> : null}</Link><Link className="btn quiet" to={`/p/${pid}/augment`}>Augment</Link><Link className="btn quiet" to={`/p/${pid}/ai`}>AI</Link><Btn look="quiet" onClick={() => setDlg("export")}>Export</Btn>{own && <Link className="btn quiet" to={`/p/${pid}/team`}>Team</Link>}</span>}
        {me.role !== "annotator" && <span className={own ? "" : "phone-only"}><Menu align="right" btnClass="icon-btn" label="Project settings" button={<Icon name="dots" />}>{(close) => <><div className="phone-only"><MenuItem onClick={() => nav(`/p/${pid}/review`)}>Review</MenuItem><MenuItem onClick={() => nav(`/p/${pid}/augment`)}>Augment</MenuItem><MenuItem onClick={() => nav(`/p/${pid}/ai`)}>AI</MenuItem><MenuItem onClick={() => { close(); setDlg("export"); }}>Export</MenuItem>{own && <MenuItem onClick={() => nav(`/p/${pid}/team`)}>Team</MenuItem>}</div>{own && <><MenuItem onClick={() => { close(); setDlg("add"); }}>Add files or labels</MenuItem><MenuItem onClick={() => { close(); setDlg("labels"); }}>Edit labels</MenuItem><MenuItem onClick={() => { close(); setDlg("settings"); }}>Project settings</MenuItem></>}</>}</Menu></span>}</Top>
      <div className="lib">
        <aside className="side" aria-label="Groups">
          <h3>Groups</h3>
          <G on={!f.group && !f.status && !f.label} label={image ? "All images" : "All recordings"} n={c.all} set={() => go({ group: "", status: "", label: "", q: "" })} />
          {p.groups.map((g) => <div className="gw" key={g.id}><G on={f.group === String(g.id)} label={g.name} n={g.count} set={() => go({ group: String(g.id) })} drop={own ? (ids) => void move(ids, g) : undefined} />
            {own && <Menu align="right" btnClass="icon-btn" label={`Change ${g.name}`} button={<Icon name="dots" size={18} />}>{(close) => <>
              <MenuItem onClick={async () => { close(); const n = await promptName("Rename group", g.name); if (n) try { await api(`/groups/${g.id}`, { method: "PATCH", body: { name: n } }); await reload(); } catch (e) { fail(e); } }}>Rename</MenuItem>
              {!g.count && <MenuItem onClick={async () => { close(); try { await api(`/groups/${g.id}`, { method: "DELETE" }); if (f.group === String(g.id)) go({ group: "" }); await reload(); } catch (e) { fail(e); } }}>Delete</MenuItem>}
              {!!g.count && p.groups.filter((x) => x.id !== g.id).slice(0, 12).map((x) => <MenuItem key={x.id} onClick={async () => { close(); try { await api(`/groups/${g.id}`, { method: "DELETE", params: { move_to: x.id } }); if (f.group === String(g.id)) go({ group: String(x.id) }); await again(); } catch (e) { fail(e); } }}>Join with {x.name}</MenuItem>)}
            </>}</Menu>}</div>)}
          {own && <button type="button" className="g med" style={{ color: "var(--ac)" }} onClick={() => void newGroup()}>New group</button>}
          <h3 style={{ marginTop: 14 }}>Smart groups</h3>
          <G on={f.status === "todo"} label="Not started" n={c.todo} set={() => go({ status: "todo", group: "", label: "" })} />
          <G on={f.status === "review"} label="Needs review" n={c.review} set={() => go({ status: "review", group: "", label: "" })} />
          {(suggested > 0 || f.status === "suggested") && <G on={f.status === "suggested"} label="With suggestions" n={suggested} set={() => go({ status: "suggested", group: "", label: "" })} />}
          {p.labels.filter((l) => l.files).map((l: Label) => <G key={l.id} on={f.label === String(l.id)} label={`With ${l.name}`} n={l.files} set={() => go({ label: String(l.id), group: "", status: "" })} />)}
          <p className="f3 small" style={{ padding: "10px 14px" }}>Smart groups fill themselves as you label.</p>
        </aside>
        <main className={"main" + (sel.size ? " picking" : "")}>
          <div className="row wrap"><div className="grow" style={{ minWidth: 280 }}><h1 className="cut" style={{ fontSize: 44, paddingBottom: 4 }}>{p.name}</h1><div className="row f2" style={{ marginTop: 6 }}><span className="num">{c.done.toLocaleString()} of {c.all.toLocaleString()} done</span><div style={{ width: "min(360px, 30vw)" }}><Bar value={c.done / (c.all || 1)} label="Done" /></div>{p.voice_type && <span className="pill">{VOICE[p.voice_type][0]}</span>}</div></div>
            <Btn size="big" onClick={() => void next()} disabled={!(c.todo + c.progress)}>{c.progress + c.review + c.done ? "Continue labelling" : "Start labelling"}</Btn></div>
          <div className="row wrap" style={{ marginTop: 22 }}>
            <button type="button" className="chip" aria-pressed={!f.status} onClick={() => go({ status: "" })}>All {c.all.toLocaleString()}</button>
            {(Object.keys(STATUS) as Status[]).map((s) => <button type="button" className="chip" key={s} aria-pressed={f.status === s} onClick={() => go({ status: s })}>{STATUS[s]} {c[s].toLocaleString()}</button>)}
            <span className="grow" /><label className="search"><Icon name="search" size={20} /><span className="sr">Search files</span><input id="find" type="search" maxLength={200} className="input" placeholder="Search files" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape") { setQ(""); (e.target as HTMLElement).blur(); } }} /></label>
          </div>
          {total === 0 && <div className="empty"><Mascot theme={image ? "orange" : "night"} size={110} /><h2>{f.q ? `Nothing is called “${f.q}”` : "No files here"}</h2>{own && !c.all && <Btn onClick={() => setDlg("add")}>Add files</Btn>}</div>}
          <div className="files" role="list" aria-label="Files">{items.map((i) => {
            const on = sel.has(i.id), who = people.find((x) => x.id === (i.assignee_id ?? p.groups.find((g) => g.id === i.group_id)?.assignee_id));
            return <div className="file" role="listitem" key={i.id} data-on={on} draggable={own} onDragStart={(e) => { e.dataTransfer.setData("apm/files", JSON.stringify(on ? [...sel] : [i.id])); e.dataTransfer.effectAllowed = "move"; }}>
              <button type="button" className="pickbox" role="checkbox" aria-checked={on} aria-label={`Select ${i.name}`} onClick={(e) => toggle(i.id, e)}><Icon name="check" size={20} w={3} /></button>
              <a href={`/p/${pid}/f/${i.id}`} data-file={i.id} aria-label={`${i.name}, ${STATUS[i.status]}`} style={{ color: "inherit", display: "block", borderRadius: 18, textDecoration: "none" }} onClick={(e: MouseEvent) => { if (e.button) return; e.preventDefault(); if (e.ctrlKey || e.metaKey || e.shiftKey) toggle(i.id, e); else open(i.id); }}>
                <div className={"shot" + (image ? "" : " wave")}>{image ? <img src={thumb(i)} alt="" loading="lazy" draggable={false} /> : <WaveThumb peaks={i.peaks} />}</div>
                <div className="meta"><span className="med cut">{i.name}</span><span className="row f2" style={{ gap: 8 }}><i className="dot" style={{ background: DOT[i.status] }} />{STATUS[i.status]}{i.duration ? <span className="f3 num">{clock(i.duration)}</span> : null}{i.second && <span className="f3">Second look</span>}<span className="grow" />{who && me.role !== "annotator" && <span title={who.name}><Mascot theme={who.theme} size={22} /></span>}</span></div>
              </a></div>;
          })}</div>
          <div ref={more} style={{ height: 1 }} />
        </main>
      </div>
      {!!sel.size && <div className="pickbar" role="toolbar" aria-label="Selected files"><strong className="semi num" style={{ marginRight: 10 }}>{sel.size.toLocaleString()} selected</strong>
        {own && <Menu up button="Move to group">{(close) => p.groups.map((g) => <MenuItem key={g.id} onClick={() => { close(); void move([...sel], g); }}>{g.name}</MenuItem>)}</Menu>}
        <Menu up button="Set status">{(close) => (Object.keys(STATUS) as Status[]).filter((s) => me.role !== "annotator" || s !== "done" || !p.review).map((s) => <MenuItem key={s} onClick={() => { close(); void act({ status: s }, `${plural(sel.size, "file")} set to ${STATUS[s]}.`); }}><i className="dot" style={{ background: DOT[s] }} />{STATUS[s]}</MenuItem>)}</Menu>
        {own && <Menu up button="Give to">{(close) => <>{people.map((x) => <MenuItem key={x.id} onClick={() => { close(); void act({ assignee_id: x.id }, `${plural(sel.size, "file")} given to ${x.name}.`); }}><Mascot theme={x.theme} size={30} />{x.name}</MenuItem>)}<hr /><MenuItem onClick={() => { close(); void act({ assignee_id: null }, "These files follow their group again."); }}>Follow the group</MenuItem></>}</Menu>}
        {own && <button type="button" onClick={async () => { if (await ask({ title: `Remove ${plural(sel.size, "file")}?`, body: "The copies in this project and their labels are deleted. Your original files are not touched. This cannot be undone.", yes: "Remove", danger: true })) try { await api(`/projects/${pid}/remove-files`, { body: { ids: [...sel] } }); setSel(new Set()); await again(); } catch (e) { fail(e); } }}>Remove</button>}
        <button type="button" onClick={() => setSel(new Set())}>Clear</button></div>}
      {dlg === "add" && <AddFiles p={p} onClose={() => setDlg("")} done={again} onImported={setImported} />}
      {dlg === "export" && <ExportDialog p={p} onClose={() => setDlg("")} />}
      {imported && <ImportDone r={imported} onClose={() => { setImported(null); nav(loc.pathname + loc.search, { replace: true, state: null }); void again(); }} />}
      {dlg === "labels" && <EditLabels p={p} onClose={() => setDlg("")} done={reload} />}
      {dlg === "settings" && <Settings p={p} onClose={() => setDlg("")} done={reload} />}
      {ui.node}
    </>
  );
}

// A small name box, used for groups.
const ui: { node: React.ReactNode; set?: (n: React.ReactNode) => void } = { node: <NameBox /> };
function NameBox() { const [n, set] = useState<React.ReactNode>(null); ui.set = set; return <>{n}</>; }
export const promptName = (title: string, start = "") => new Promise<string | null>((ok) => {
  const end = (v: string | null) => { ui.set?.(null); ok(v); };
  ui.set?.(<Dialog title={title} onClose={() => end(null)}><form className="col" onSubmit={(e) => { e.preventDefault(); const v = String(new FormData(e.currentTarget).get("n") ?? "").trim(); if (v) end(v); }}><Field label="Name"><input name="n" className="input" autoFocus defaultValue={start} maxLength={160} onFocus={(e) => e.target.select()} /></Field><footer className="row" style={{ justifyContent: "flex-end" }}><Btn look="line" onClick={() => end(null)}>Cancel</Btn><Btn type="submit">Save</Btn></footer></form></Dialog>);
});

function AddFiles({ p, onClose, done, onImported }: { p: Project; onClose: () => void; done: () => Promise<void>; onImported: (r: Imported) => void }) {
  const { fail } = useApp();
  const [prog, setProg] = useState<[number, number] | null>(null), [sent, setSent] = useState<Sent | null>(null);
  const add = async (l: Pick[]) => {
    const r: Sent = { added: 0, same: 0, skipped: [], label_files: [] };
    try {
      setSent(null); try { await sendFiles(p.id, l, (a, b) => setProg([a, b]), undefined, r); } finally { setSent(r); }
      if (r.label_files.length) onImported(await api<Imported>(`/projects/${p.id}/import-labels`, { method: "POST" }));
      await done();
      if (r.label_files.length && !r.added && !r.skipped.length) onClose();
    } catch (e) { fail(e); void done(); }
    setProg(null);
  };
  return <Dialog title="Add files or labels" onClose={onClose} locked={!!prog}><DropZone kind={p.kind} theme={p.kind === "image" ? "snowy" : "night"} onPicks={add} /><p className="f2 small">A folder joins the group with the same name, or becomes a new group. Label files are read too: {p.kind === "image" ? "COCO, YOLO, Pascal VOC, CSV or JSON" : "Audacity, Praat TextGrid, RTTM, SRT, WebVTT, CSV or JSON"}.</p>
    {prog && <><span className="num">Copying {prog[0]} of {plural(prog[1], "file")}</span><Bar value={prog[0] / prog[1]} label="Copying files" /></>}
    {sent && <p className="med" role="status">{plural(sent.added, "file")} added.{sent.same ? ` ${plural(sent.same, "file was", "files were")} already here.` : ""}</p>}{sent && <Skipped list={sent.skipped} open={!sent.added} />}<footer><Btn disabled={!!prog} onClick={onClose}>Close</Btn></footer></Dialog>;
}
function Settings({ p, onClose, done }: { p: Project; onClose: () => void; done: () => Promise<void> }) {
  const { fail, ask } = useApp(), nav = useNavigate(), [name, setName] = useState(p.name), [review, setReview] = useState(p.review), [keep, setKeep] = useState(p.keep_groups);
  return <Dialog title="Project settings" onClose={onClose}>
    <Field label="Project name"><input className="input" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} /></Field>
    <div className="row"><div className="grow"><div className="semi">Review every file</div><div className="f2 small">A file counts as done once a reviewer approves it</div></div><Toggle on={review} set={setReview} label="Review every file" /></div>
    <div className="row"><div className="grow"><div className="semi">Keep each group together</div><div className="f2 small">Stops near-identical files landing in both training and test data</div></div><Toggle on={keep} set={setKeep} label="Keep each group together" /></div>
    <footer><Btn look="quiet" style={{ marginRight: "auto", color: "var(--bad)" }} onClick={async () => { if (await ask({ title: "Delete this project?", body: `Every label and the project's copies of ${plural(p.counts.all, "file")} are deleted. Your original files are not touched. This cannot be undone.`, yes: "Delete project", danger: true, type: p.name })) try { await api(`/projects/${p.id}/delete`, { body: { name: p.name } }); nav("/"); } catch (e) { fail(e); } }}>Delete project</Btn><Btn look="line" onClick={onClose}>Cancel</Btn><Btn onClick={async () => { try { await api(`/projects/${p.id}`, { method: "PATCH", body: { name, review, keep_groups: keep } }); await done(); onClose(); } catch (e) { fail(e); } }}>Save</Btn></footer>
  </Dialog>;
}
