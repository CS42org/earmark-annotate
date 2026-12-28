import { useState } from "react";
import { api } from "../api";
import type { Project } from "../api";
import { Btn, Dialog, Field, Icon, useApp } from "../ui";
import { badLabels, LabelRows } from "./NewProject";

export function EditLabels({ p, onClose, done }: { p: Project; onClose: () => void; done: () => Promise<void> }) {
  const { fail, say, ask } = useApp(), [l, setL] = useState<{ id?: number; name: string; color: string }[]>(p.labels);
  const save = async (force = false) => {
    const bad = badLabels(l); if (bad) return say(bad);
    try { await api(`/projects/${p.id}/labels`, { method: "PUT", params: { force }, body: l.map(({ id, name, color }) => ({ id, name, color })) }); await done(); onClose(); } catch (e) {
      if ((e as { status?: number }).status === 409 && !force) { if (await ask({ title: "Remove a label that is in use?", body: (e as Error).message, yes: "Remove it", danger: true })) await save(true); } else fail(e);
    }
  };
  return <Dialog title="Labels" onClose={onClose}><LabelRows labels={l} set={setL} /><footer><Btn look="line" onClick={onClose}>Cancel</Btn><Btn onClick={() => void save()}>Save</Btn></footer></Dialog>;
}

/** Names for keypoints, and which ones are joined by a line. */
export function Skeleton({ p, onClose, done }: { p: Project; onClose: () => void; done: () => Promise<void> }) {
  const { fail } = useApp(), [text, setText] = useState(p.skeleton?.points.join("\n") ?? "Left ear\nRight ear\nNose\nLeft paw\nRight paw"), [edges, setEdges] = useState<[number, number][]>(p.skeleton?.edges ?? [[0, 2], [1, 2], [2, 3], [2, 4]]), [from, setFrom] = useState<number | null>(null);
  const pts = text.split("\n").map((s) => s.trim()).filter(Boolean).slice(0, 100), good = edges.filter(([a, b]) => a < pts.length && b < pts.length);
  const at = (i: number): [number, number] => [210 + 150 * Math.cos((2 * Math.PI * i) / pts.length - Math.PI / 2), 150 + 112 * Math.sin((2 * Math.PI * i) / pts.length - Math.PI / 2)];
  const tap = (i: number) => { if (from === null) return setFrom(i); if (from !== i) setEdges(good.some(([a, b]) => (a === from && b === i) || (a === i && b === from)) ? good.filter(([a, b]) => !((a === from && b === i) || (a === i && b === from))) : [...good, [from, i]]); setFrom(null); };
  return <Dialog title="Points to place" wide onClose={onClose}><p className="f2">Write one name on each line, in the order you want to place them. Then click two points in the drawing to join or separate them.</p>
    <div className="row wrap" style={{ alignItems: "stretch" }}><div style={{ flex: "1 1 240px" }}><Field label="Points"><textarea className="input" rows={11} value={text} onChange={(e) => { setText(e.target.value); setFrom(null); }} /></Field></div>
      <svg viewBox="0 0 420 300" style={{ flex: "1 1 380px", background: "var(--p)", borderRadius: 18 }} role="group" aria-label="Which points are joined">{good.map(([a, b]) => <line key={`${a}-${b}`} x1={at(a)[0]} y1={at(a)[1]} x2={at(b)[0]} y2={at(b)[1]} stroke="var(--ac)" strokeWidth="4" />)}{pts.map((s, i) => <g key={i} role="button" tabIndex={0} aria-label={s} style={{ cursor: "pointer" }} onClick={() => tap(i)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); tap(i); } }}><circle cx={at(i)[0]} cy={at(i)[1]} r="13" fill={from === i ? "var(--ac)" : "var(--bg)"} stroke="var(--ac)" strokeWidth="3" /><text x={at(i)[0]} y={at(i)[1] + (at(i)[1] < 150 ? -20 : 31)} textAnchor="middle" fontSize="13" fill="var(--fg)">{s.slice(0, 18)}</text></g>)}</svg></div>
    <footer>{p.skeleton && <Btn look="quiet" style={{ marginRight: "auto" }} onClick={async () => { try { await api(`/projects/${p.id}`, { method: "PATCH", body: { skeleton: null } }); await done(); onClose(); } catch (e) { fail(e); } }}>Use free points</Btn>}<Btn look="line" onClick={onClose}>Cancel</Btn><Btn disabled={!pts.length} onClick={async () => { try { await api(`/projects/${p.id}`, { method: "PATCH", body: { skeleton: { points: pts, edges: good } } }); await done(); onClose(); } catch (e) { fail(e); } }}><Icon name="check" size={18} />Save</Btn></footer></Dialog>;
}
