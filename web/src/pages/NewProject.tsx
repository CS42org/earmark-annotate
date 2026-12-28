import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useNavigate } from "react-router";
import { api, LABEL_COLORS, plural, VOICE } from "../api";
import type { Label, Project, ProjectCard, VoiceType } from "../api";
import { fromDrop, fromInput, sendFiles } from "../lib";
import type { Pick, Sent } from "../lib";
import { Bar, Btn, Field, Icon, Mascot, Menu, MenuItem, Problem, Seg, Toggle, Top, useApp } from "../ui";

type Draft = { id?: number; name: string; color: string };
const START: Record<string, string[]> = { image: ["Cat", "Owl"], speech: ["Speaker A", "Speaker B"], health: ["Vowel", "Breath in", "Breath out", "Cough"], clip: ["Happy", "Sad", "Angry", "Neutral"], sounds: ["Hoot", "Bark", "Engine"] };

export const DropZone = ({ kind, onPicks, children, theme }: { kind: "image" | "voice"; onPicks: (p: Pick[]) => void; children?: ReactNode; theme: "orange" | "night" | "snowy" }) => {
  const [over, setOver] = useState(false), { say } = useApp();
  const files = useRef<HTMLInputElement>(null), folder = useRef<HTMLInputElement>(null);
  const take = (l: FileList | null) => { const p = fromInput(l); if (p.length) onPicks(p); };
  return (
    <div className={"drop" + (over ? " over" : "")} data-testid="drop" onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); void fromDrop(e.dataTransfer).then((p) => (p.length ? onPicks(p) : say("There are no files in what you dropped."))); }}>
      <Mascot theme={theme} size={88} />
      <strong className="semi" style={{ fontSize: 18 }}>Drop {kind === "image" ? "images" : "recordings"} or a folder here</strong>
      <span className="f2 small">{kind === "image" ? "JPG, PNG, WebP, TIFF, BMP" : "WAV, MP3, FLAC, M4A, OGG"} or a ZIP</span>
      <div className="row" style={{ marginTop: 8 }}><Btn onClick={() => folder.current?.click()}>Browse folder</Btn><Btn look="line" onClick={() => files.current?.click()}>Files</Btn></div>
      <input ref={files} hidden type="file" multiple aria-label="Choose files" accept={kind === "image" ? ".jpg,.jpeg,.png,.webp,.tif,.tiff,.bmp,.zip,.json,.txt,.xml,.yaml,.csv" : ".wav,.mp3,.flac,.m4a,.ogg,.zip,.txt,.json,.TextGrid,.rttm,.srt,.vtt,.csv"} onChange={(e) => { take(e.target.files); e.target.value = ""; }} />
      <input ref={folder} hidden type="file" multiple aria-label="Choose a folder" {...{ webkitdirectory: "" }} onChange={(e) => { take(e.target.files); e.target.value = ""; }} />
      {children}
    </div>
  );
};
export const Skipped = ({ list, open }: { list: Sent["skipped"]; open?: boolean }) => list.length ? <details className="sub small" open={open || list.length <= 5}><summary className="med">{plural(list.length, "file")} could not be used</summary><ul className="f2" style={{ maxHeight: 160, overflow: "auto", marginTop: 8 }}>{list.slice(0, 200).map((s, i) => <li key={i}><span className="med">{s.name}</span>: {s.why}</li>)}</ul></details> : null;

export function LabelRows({ labels, set }: { labels: Draft[]; set: (l: Draft[]) => void }) {
  const edit = (i: number, d: Partial<Draft>) => set(labels.map((x, k) => (k === i ? { ...x, ...d } : x)));
  const box = useRef<HTMLDivElement>(null);
  const add = () => { const used = new Set(labels.map((l) => l.color.toUpperCase())); set([...labels, { name: "", color: LABEL_COLORS.find((c) => !used.has(c)) ?? LABEL_COLORS[labels.length % 8] }]); fresh.current = true; };
  const fresh = useRef(false);
  useLayoutEffect(() => { if (fresh.current) { fresh.current = false; [...(box.current?.querySelectorAll<HTMLInputElement>(".lab > input") ?? [])].at(-1)?.focus(); } }, [labels.length]);
  return (
    <div className="col" ref={box} style={{ gap: 10 }}>
      {labels.map((l, i) => <div className="sub lab" key={l.id ?? "n" + i}>
        <Menu label={`Colour of ${l.name || "new label"}`} btnClass="sw-btn icon-btn" button={<span className="sw" style={{ background: l.color }} />}>{(close) => <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 6 }}>{LABEL_COLORS.map((c) => <button key={c} type="button" role="menuitemradio" aria-checked={c === l.color} aria-label={c} style={{ width: 44, minHeight: 44, padding: 6, justifyContent: "center" }} onClick={() => { edit(i, { color: c }); close(); }}><span className="sw" style={{ width: 30, height: 30, borderRadius: 9, background: c, outline: c === l.color ? "3px solid var(--fg)" : undefined }} /></button>)}</div>}</Menu>
        <input aria-label={`Label ${i + 1}`} placeholder="Label name" value={l.name} maxLength={80} onChange={(e) => edit(i, { name: e.target.value })} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} />
        {i < 9 && <kbd className="key">{i + 1}</kbd>}
        <button type="button" className="icon-btn" aria-label={`Remove ${l.name || "label"}`} onClick={() => set(labels.filter((_, k) => k !== i))}><Icon name="x" size={18} /></button>
      </div>)}
      <button type="button" className="dashed" onClick={add}>Add a label</button>
    </div>
  );
}
export const badLabels = (l: Draft[]) => { const n = l.map((x) => x.name.trim().toLowerCase()); return n.some((x) => !x) ? "Give every label a name, or remove the empty one." : new Set(n).size !== n.length ? "Two labels have the same name." : ""; };

export function NewProject({ kind }: { kind: "image" | "voice" }) {
  const { me, fail, say } = useApp(), nav = useNavigate();
  const [p, setP] = useState<Project | null>(null), [name, setName] = useState(""), [type, setType] = useState<VoiceType>("speech");
  const [labels, setLabels] = useState<Draft[]>(START[kind === "image" ? "image" : "speech"].map((n, i) => ({ name: n, color: LABEL_COLORS[i] })));
  const [touched, setTouched] = useState(false), [mode, setMode] = useState<"folder" | "date" | "name">("folder");
  const [prog, setProg] = useState<[number, number] | null>(null), [sent, setSent] = useState<Sent | null>(null), [keep, setKeep] = useState(true), [busy, setBusy] = useState(false);
  const { data: others } = { data: useOthers(kind) };
  const pid = useRef<number | null>(null), stop = useRef<AbortController | null>(null), started = useRef(false);

  // A project that was never started is removed again.
  useEffect(() => () => { stop.current?.abort(); if (pid.current && !started.current) void api(`/projects/${pid.current}/delete`, { body: { name: "" } }).catch(() => {}); }, []);
  if (me.role !== "owner") return <><Top /><Problem text="Only the owner can create projects" /></>;

  const add = async (picks: Pick[]) => {
    if (prog) return;
    try {
      setProg([0, picks.length]);
      if (!pid.current) pid.current = (await api<ProjectCard>("/projects", { body: { name: name || "Untitled project", kind, voice_type: kind === "voice" ? type : null } })).id;
      if (!name) { const top = picks[0].path.split("/")[0]; setName(picks[0].path.includes("/") || /\.zip$/i.test(top) ? tidy(top) : ""); }
      stop.current = new AbortController();
      const r: Sent = { added: 0, same: 0, skipped: [], label_files: [] };
      try { await sendFiles(pid.current, picks, (a, b) => setProg([a, b]), stop.current.signal, r); }
      finally { setSent((s) => (s ? { added: s.added + r.added, same: s.same + r.same, skipped: [...s.skipped, ...r.skipped], label_files: [...s.label_files, ...r.label_files] } : r)); }
      setP(await api<Project>(`/projects/${pid.current}/regroup`, { body: { mode } }));
    } catch (e) { fail(e); if (pid.current) setP(await api<Project>(`/projects/${pid.current}`).catch(() => null)); }
    setProg(null);
  };
  const group = async (m: typeof mode) => { setMode(m); if (pid.current) try { setP(await api<Project>(`/projects/${pid.current}/regroup`, { body: { mode: m } })); } catch (e) { fail(e); } };
  const files = sent?.label_files ?? [], own = files.length && !touched ? [] : labels; // labels that arrive with the files replace the examples
  const start = async () => {
    const bad = badLabels(own);
    if (bad) return say(bad);
    if (!name.trim()) { say("Give the project a name."); document.getElementById("pname")?.focus(); return; }
    setBusy(true);
    try {
      await api(`/projects/${pid.current}/labels`, { method: "PUT", body: own.map((l) => ({ name: l.name, color: l.color })) });
      await api(`/projects/${pid.current}`, { method: "PATCH", body: { name, keep_groups: keep, draft: false, voice_type: kind === "voice" ? type : undefined } });
      started.current = true;
      const imported = files.length ? await api(`/projects/${pid.current}/import-labels`, { method: "POST" }).catch((e) => { fail(e); return null; }) : null;
      nav(`/p/${pid.current}`, { replace: true, state: imported ? { imported } : null });
    } catch (e) { fail(e); setBusy(false); }
  };
  const count = p?.counts.all ?? 0, thing = kind === "image" ? "image" : "recording";
  return (
    <>
      <Top />
      <main className="page" style={{ paddingBottom: 0 }}>
        <div className="hero" style={{ padding: "8px 0 26px" }}><h1>New {kind === "image" ? "image" : "voice"} project</h1><p style={{ fontSize: 18 }}>Three steps on one screen. You can change all of this later.</p></div>
        {kind === "voice" && <div className="kinds" role="radiogroup" aria-label="What are you labelling?" style={{ marginBottom: 18 }}>{(Object.keys(VOICE) as VoiceType[]).map((v) => <button type="button" className="kind" role="radio" aria-checked={type === v} key={v} onClick={() => { setType(v); if (!touched) setLabels(START[v].map((n, i) => ({ name: n, color: LABEL_COLORS[i] }))); }}><strong className="semi">{VOICE[v][0]}</strong><span>{VOICE[v][1]}</span></button>)}</div>}
        <div className="steps">
          <section className="card step"><header><b>1</b><h2>Add your files</h2></header>
            <DropZone kind={kind} theme={kind === "image" ? "snowy" : "night"} onPicks={add} />
            {prog && <div className="sub col" style={{ gap: 8 }}><span className="med num">Copying {prog[0].toLocaleString()} of {plural(prog[1], "file")}</span><Bar value={prog[0] / prog[1]} label="Copying files" /><Btn look="quiet" size="sm" onClick={() => stop.current?.abort()}>Stop</Btn></div>}
            {!!count && !prog && <div className="sub row"><div className="grow"><div className="semi">{plural(count, thing)} added</div><div className="f2 small">{sent?.same ? `${plural(sent.same, "copy", "copies")} of the same file skipped` : "Your originals were not changed"}</div></div><span style={{ color: "var(--ac)" }}><Icon name="check" size={28} w={2.4} /></span></div>}
            {!!sent && <Skipped list={sent.skipped} open={!count} />}
          </section>
          <section className="card step"><header><b>2</b><h2>Check the groups</h2></header>
            <Seg label="Group by" value={mode} set={(m) => void group(m)} options={[["folder", "Folder"], ["date", "Date"], ["name", "File name"]]} />
            {!p?.groups.length && <p className="f3" style={{ padding: "18px 6px" }}>Groups appear here once you add files. Each folder becomes a group.</p>}
            <div className="col" style={{ gap: 10, maxHeight: 420, overflow: "auto" }}>{p?.groups.map((x) => <GroupRow key={x.id} g={x} kind={kind} onName={async (n) => { try { await api(`/groups/${x.id}`, { method: "PATCH", body: { name: n } }); setP({ ...p, groups: p.groups.map((y) => (y.id === x.id ? { ...y, name: n } : y)) }); } catch (e) { fail(e); } }} />)}</div>
            <div className="sub row" style={{ marginTop: "auto" }}><div className="grow"><div className="semi">Keep each group together</div><div className="f2 small">Stops near-identical files landing in both training and test data</div></div><Toggle on={keep} set={setKeep} label="Keep each group together" /></div>
          </section>
          <section className="card step"><header><b>3</b><h2>Set your labels</h2></header>
            {!!files.length && <div className="sub"><div className="semi">{plural(files.length, "label file")} found</div><div className="f2 small">The labels inside are added when you create the project.</div></div>}
            <LabelRows labels={own} set={(l) => { setTouched(true); setLabels(l); }} />
            <p className="f3 small">Press a label’s number while you work to switch to it.</p>
            {!!others.length && <Menu btnClass="btn quiet" button="Reuse labels from another project">{(close) => others.map((o) => <MenuItem key={o.id} onClick={async () => { close(); try { const d = await api<Project>(`/projects/${o.id}`); setLabels(d.labels.map((l: Label) => ({ name: l.name, color: l.color }))); setTouched(true); } catch (e) { fail(e); } }}>{o.name}</MenuItem>)}</Menu>}
          </section>
        </div>
        <div className="sticky-foot"><div style={{ width: "min(620px, 100%)" }}><Field label="Project name"><input id="pname" className="input" value={name} maxLength={120} placeholder={kind === "image" ? "Garden visitors" : "Night recordings"} onChange={(e) => setName(e.target.value)} /></Field></div><span className="grow" /><Btn look="line" size="big" onClick={() => nav("/")}>Cancel</Btn><Btn size="big" disabled={!count || !!prog || busy} onClick={() => void start()}>Create project</Btn></div>
      </main>
    </>
  );
}
const tidy = (s: string) => { const t = s.replace(/\.zip$/i, "").replace(/[_-]+/g, " ").trim(); return t.charAt(0).toUpperCase() + t.slice(1); };
function useOthers(kind: string) { const [d, set] = useState<ProjectCard[]>([]); useEffect(() => { api<ProjectCard[]>("/projects").then((l) => set(l.filter((x) => x.kind === kind))).catch(() => {}); }, [kind]); return d; }
function GroupRow({ g, kind, onName }: { g: Project["groups"][number] & { cover?: { id: number; v: string } | null }; kind: string; onName: (n: string) => void }) {
  const [n, setN] = useState(g.name);
  useEffect(() => setN(g.name), [g.name]);
  return <div className="sub row" style={{ padding: 12 }}>{kind === "image" && g.cover ? <img className="pic" alt="" loading="lazy" src={`/api/items/${g.cover.id}/thumb?v=${g.cover.v}`} /> : <span className="pic" style={{ display: "grid", placeItems: "center", color: "var(--f3)" }}><Icon name={kind === "image" ? "box" : "seg"} size={30} /></span>}
    <div className="grow lab" style={{ display: "block" }}><input aria-label={`Name of group ${g.name}`} style={{ width: "100%", fontWeight: 600 }} value={n} maxLength={160} onChange={(e) => setN(e.target.value)} onBlur={() => { if (n.trim() && n !== g.name) onName(n.trim()); else setN(g.name); }} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLElement).blur()} /><div className="f2 small" style={{ padding: "0 6px" }}>{plural(g.count, kind === "image" ? "image" : "recording")}</div></div></div>;
}
