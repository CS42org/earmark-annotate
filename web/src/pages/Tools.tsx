import { useState } from "react";
import { Key, KeyTable, keyOf } from "../keys";
import { Story } from "../stories";
import { IMAGE_TOOLS, VOICE_TOOLS } from "../tools";
import type { Tool } from "../tools";
import { Icon, Top, useApp } from "../ui";

function Tile({ t }: { t: Tool }) {
  const { me } = useApp(), [on, setOn] = useState(false);
  return <div className="card col" tabIndex={0} style={{ padding: 16, gap: 10 }} onPointerEnter={() => setOn(true)} onPointerLeave={() => setOn(false)} onFocus={() => setOn(true)} onBlur={() => setOn(false)}><Story name={t.story} play={on} /><div className="row" style={{ gap: 10 }}><Icon name={t.icon} /><strong className="semi grow">{t.name}</strong><Key k={keyOf(t.action, me.keys)} /></div><p className="f2 small">{t.what}</p></div>;
}
const grid = { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(270px, 1fr))", gap: 16, margin: "14px 0 34px" };
export const Tools = () => <><Top back="/" title="Tools" /><main className="page"><h1>Tools</h1><p className="f2" style={{ margin: "8px 0 26px", fontSize: 18 }}>Point at one to see what it does. The same pictures play over each tool while you work.</p><h2>Images</h2><div style={grid}>{IMAGE_TOOLS.map((t) => <Tile key={t.id} t={t} />)}</div><h2>Voice</h2><div style={grid}>{VOICE_TOOLS.map((t) => <Tile key={t.id} t={t} />)}</div></main></>;
export const ShortcutsPage = () => <><Top back="/" title="Shortcuts" /><main className="page"><h1 style={{ marginBottom: 24 }}>Shortcuts</h1><div className="card"><KeyTable /></div></main></>;
