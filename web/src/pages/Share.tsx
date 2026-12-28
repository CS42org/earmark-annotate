import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { api, plural, url } from "../api";
import type { Project } from "../api";
import { flushAll } from "../doc";
import { Btn, Dialog, Loading, Toggle, useApp, useLoad } from "../ui";

export type Imported = { files: number; added: number; repeated: number; unusable: number; on: number; new_labels: string[]; problems: string[] };
export function ImportDone({ r, onClose }: { r: Imported; onClose: () => void }) {
  return <Dialog title={r.added ? `${plural(r.added, "label")} added` : "No labels were added"} onClose={onClose}>
    <div className="col f2" style={{ gap: 6 }}>{!!r.added && <p>They are on {plural(r.on, "file")}, read from {plural(r.files, "label file")}.</p>}{!!r.new_labels.length && <p>New label names: {r.new_labels.slice(0, 12).join(", ")}{r.new_labels.length > 12 ? ` and ${r.new_labels.length - 12} more` : ""}.</p>}{!!r.repeated && <p>{plural(r.repeated, "label was", "labels were")} already here.</p>}{!!r.unusable && <p>{plural(r.unusable, "label")} could not be used, because the shape is empty or outside the file.</p>}</div>
    {!!r.problems.length && <details className="sub small" open={!r.added || r.problems.length <= 5}><summary className="med">{plural(r.problems.length, "thing")} to look at</summary><ul className="f2" style={{ maxHeight: 200, overflow: "auto", marginTop: 8 }}>{r.problems.map((x, i) => <li key={i}>{x}</li>)}</ul></details>}
    <footer><Btn onClick={onClose}>OK</Btn></footer></Dialog>;
}

type F = [string, string, string];
export const FORMATS: Record<"image" | "voice", F[]> = {
  image: [["coco", "COCO", "Boxes, outlines, masks and keypoints in one JSON file"], ["yolo", "YOLO boxes", "One text file for each image, with data.yaml"], ["yolo-seg", "YOLO outlines", "The same, with polygons for segmentation"], ["voc", "Pascal VOC", "One XML file for each image, boxes only"], ["masks", "PNG masks", "One picture for each image, a number per label"], ["csv", "CSV", "A table you can open in Excel"], ["json", "Everything", "Our own JSON. Nothing is lost, and it can be read back"]],
  voice: [["json", "Everything", "Our own JSON. Nothing is lost, and it can be read back"], ["csv", "CSV", "A table you can open in Excel"], ["audacity", "Audacity", "Label tracks, one text file for each recording"], ["textgrid", "Praat TextGrid", "Tiers for segments, words and markers"], ["rttm", "RTTM", "Who spoke when, for speaker models"], ["srt", "SRT subtitles", "Timed text"], ["vtt", "WebVTT", "Timed text with speaker names"]],
};
type Split = { train: number; val: number; test: number; none: number; keep_groups: boolean };
type Checks = { files: number; done: number; labels: number; left_out: Record<string, number>; found: { what: string; files: number; items: { id: number; name: string }[] }[] };
const SAYS: Record<string, string> = { empty: "without any label", nolabel: "with a shape that has no label name", small: "with a very small label", overlap: "with two labels on the same thing", review: "waiting for review", unfinished: "started but not finished" };

export function SplitPart({ p, onChange }: { p: Project; onChange?: (s: Split) => void }) {
  const { fail, me } = useApp(), s = useLoad(() => api<Split>(`/projects/${p.id}/split`), [p.id], true), [v, setV] = useState([70, 20, 10]);
  const d = s.data, n = d ? d.train + d.val + d.test + d.none : 0, sum = v[0] + v[1] + v[2], names = ["Training", "Validation", "Test"], got = d ? [d.train, d.val, d.test] : [0, 0, 0], colours = ["var(--ac)", "#F5A524", "#8E4EC6"];
  return <div className="sub col" style={{ gap: 12 }}>
    <div className="splitbar" aria-hidden="true">{(d && d.none < n ? got : v).map((x, i) => x > 0 && <i key={i} style={{ flexGrow: x, background: colours[i] }} />)}</div>
    <div className="row wrap">{names.map((x, i) => <label key={x} className="row small" style={{ gap: 8 }}><i className="dot" style={{ background: colours[i] }} />{x}<input className="input num" type="number" min={0} max={100} value={v[i]} disabled={me.role !== "owner"} onChange={(e) => setV(v.map((y, k) => (k === i ? Number(e.target.value) : y)))} style={{ width: 76, minHeight: 36, padding: "0 8px" }} />%{!!d && d.none < n && <span className="f3 num">{got[i].toLocaleString()}</span>}</label>)}</div>
    <div className="row"><span className="f3 small grow">{d?.keep_groups ? "Each group stays in one part, so the numbers can differ a little." : "Files are shuffled the same way every time."}{!!d?.none && d.none < n ? ` ${plural(d.none, "new file")} not in a part yet.` : ""}</span>{me.role === "owner" && <Btn look="line" size="sm" disabled={sum !== 100 || !v[0]} onClick={async () => { try { const r = await api<Split>(`/projects/${p.id}/split`, { body: { train: v[0], val: v[1], test: v[2] } }); s.set(r); onChange?.(r); } catch (e) { fail(e); } }}>{d && d.none < n ? "Divide again" : "Divide"}</Btn>}</div>
    {!!d?.keep_groups && d.none < n && v.some((x, i) => x > 0 && !got[i]) && <p className="small" style={{ color: "var(--warn)" }}>There are too few groups to fill every part. Make more groups, or turn off “Keep each group together” in the project settings.</p>}
    {sum !== 100 && <p className="small bad">The three parts must add up to 100. Now they add up to {sum}.</p>}
  </div>;
}

/** Makes the ZIP first and then downloads it, so a problem is explained here and not by the browser. */
export function SaveZip({ path, params, done, children }: { path: string; params: Record<string, unknown>; done: () => void; children: ReactNode }) {
  const { fail } = useApp(), [busy, setBusy] = useState(false), stop = useRef<AbortController | null>(null);
  useEffect(() => () => stop.current?.abort(), []);
  return <Btn disabled={busy} onClick={async () => {
    setBusy(true); stop.current = new AbortController();
    try { const r = await api<{ url: string; name: string }>(path, { params: { ...params, ready: true }, signal: stop.current.signal }), a = document.createElement("a"); a.href = url(r.url, { name: r.name }); a.download = ""; a.click(); done(); } catch (e) { fail(e); setBusy(false); }
  }}>{busy ? "Making the ZIP…" : children}</Btn>;
}
/** The format used last time, if it is still one of ours. */
export const lastFormat = (kind: Project["kind"]) => { const k = localStorage.getItem("apm-fmt-" + kind), l = FORMATS[kind]; return l.some((f) => f[0] === k) ? k! : l[0][0]; };

export function ExportDialog({ p, onClose }: { p: Project; onClose: () => void }) {
  const list = FORMATS[p.kind], [fmt, setFmt] = useState(() => lastFormat(p.kind)), [only, setOnly] = useState<"done" | "all" | null>(null), [files, setFiles] = useState(false), [parts, setParts] = useState(false), [ready, setReady] = useState<Split | null>(null);
  const c = useLoad(() => flushAll().then(() => api<Checks>(`/projects/${p.id}/checks`)), [p.id]), d = c.data;
  const which = only ?? (d && !d.done ? "all" : "done"), lost = d?.left_out[fmt] ?? 0, name = list.find((f) => f[0] === fmt)?.[1] ?? "";
  const s = useLoad(() => api<Split>(`/projects/${p.id}/split`), [p.id], true), split = ready ?? s.data, can = !!split && split.train + split.val + split.test > 0;
  return <Dialog title="Export labels" wide onClose={onClose}>{c.error ? <p className="bad" role="alert">{c.error}</p> : !d ? <Loading /> : <>
    <div className="fmts" role="radiogroup" aria-label="Format">{list.map(([k, n, what]) => <button type="button" role="radio" aria-checked={fmt === k} className="kind" key={k} onClick={() => { setFmt(k); localStorage.setItem("apm-fmt-" + p.kind, k); }}><strong className="semi">{n}</strong><span>{what}</span></button>)}</div>
    {!!lost && <p className="small" role="status" style={{ color: "var(--warn)" }}>{plural(lost, "label")} cannot be stored in {name} and will be left out. Choose Everything to keep them all.</p>}
    <div className="col" style={{ gap: 14 }}>
      <div className="row wrap"><span className="semi grow">Which files</span><div className="seg" role="group" aria-label="Which files"><button type="button" aria-pressed={which === "done"} disabled={!d.done} onClick={() => setOnly("done")}>Done, {d.done.toLocaleString()}</button><button type="button" aria-pressed={which === "all"} onClick={() => setOnly("all")}>All, {d.files.toLocaleString()}</button></div></div>
      <div className="row"><div className="grow"><div className="semi">Include the {p.kind === "image" ? "images" : "recordings"}</div><div className="f2 small">Puts copies in the ZIP, next to the labels</div></div><Toggle on={files} set={setFiles} label="Include the files" /></div>
      <div className="row"><div className="grow"><div className="semi">Divide into training, validation and test</div><div className="f2 small">Each part gets its own folder</div></div><Toggle on={parts} set={setParts} label="Divide into parts" /></div>
      {parts && <SplitPart p={p} onChange={setReady} />}
    </div>
    {!!d.found.length && <details className="sub small"><summary className="med">Before you send files: {plural(d.found.length, "thing")} to look at</summary><ul style={{ marginTop: 8, display: "grid", gap: 8 }}>{d.found.map((f) => <li key={f.what}><span className="med">{plural(f.files, "file")} {SAYS[f.what]}</span><div className="row wrap" style={{ gap: 4 }}>{f.items.slice(0, 6).map((i) => <Link key={i.id} className="btn quiet sm" style={{ padding: "0 8px" }} to={`/p/${p.id}/f/${i.id}`}>{i.name}</Link>)}</div></li>)}</ul></details>}
    <footer><Btn look="line" onClick={onClose}>Cancel</Btn>{parts && !can ? <Btn disabled>Divide the files first</Btn> : <SaveZip path={`/projects/${p.id}/export`} params={{ format: fmt, only: which, files, split: parts }} done={onClose}>Export {name}</SaveZip>}</footer></>}
  </Dialog>;
}
