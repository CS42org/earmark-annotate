import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, here, plural } from "../api";
import type { ProjectCard } from "../api";
import { MASCOTS, WAVES } from "../art";
import { Bar, Btn, Mascot, Menu, MenuItem, Problem, Top, useApp, useLoad } from "../ui";

const g = (k: keyof typeof MASCOTS, x: number, y: number, s: number) => <g transform={`translate(${x} ${y}) scale(${s / 64})`} dangerouslySetInnerHTML={{ __html: MASCOTS[k] }} />;
const Chip = ({ x, y, w, c, children, dark }: { x: number; y: number; w: number; c: string; children: string; dark?: boolean }) => <g className="a-chip"><rect x={x} y={y} width={w} height={32} rx={8} fill={c} /><text x={x + w / 2} y={y + 23} textAnchor="middle" fill={dark ? "#2B1B0E" : "#fff"}>{children}</text></g>;
const Cursor = ({ className }: { className: string }) => <path className={className} d="M0 0 L0 26 L6.500 20.500 L10.500 29.500 L15 27.500 L11 18.800 L19.500 18.300 Z" fill="#17130F" stroke="#fff" strokeWidth="2.200" strokeLinejoin="round" />;
const PTS = [[528, 44], [616, 78], [676, 46], [700, 158], [718, 200], [704, 244], [664, 254], [548, 254], [520, 160]];

const CatArt = () => (
  <svg className="hero-art cats" viewBox="0 0 912 300" aria-hidden="true">
    <path d="M0 262 C180 232 420 236 912 256 V300 H0 Z" fill="var(--hill)" />
    <path d="M96 262 q-8 -46 -30 -58 M100 262 q2 -60 22 -80 M106 262 q12 -36 34 -42" stroke="#86A671" strokeWidth="9" fill="none" strokeLinecap="round" />
    {g("snowy", 196, 72, 196)}
    <g className="a-box"><rect x="188" y="76" width="204" height="190" rx="3" fill="#3B8EEA" fillOpacity=".13" stroke="#3B8EEA" strokeWidth="4" vectorEffect="non-scaling-stroke" /></g>
    <g className="a-dots">{[[188, 76], [392, 76], [188, 266], [392, 266]].map(([x, y]) => <circle key={`${x}${y}`} cx={x} cy={y} r="6.800" fill="#fff" stroke="#3B8EEA" strokeWidth="3" />)}</g>
    <Chip x={186} y={34} w={58} c="#3B8EEA">Cat</Chip>
    {g("orange", 496, 44, 222)}
    <path className="a-line" pathLength={1} d="M528 44 L586 78 L616 78 L676 46 L682 140 L700 158 L682 184 L718 200 L704 244 L664 254 H548 L550 206 L566 184 L520 160 L526 140 Z" fill="#8E4EC6" stroke="#8E4EC6" strokeWidth="4" strokeLinejoin="round" />
    {PTS.map(([x, y], i) => <circle key={i} className="a-pt" style={{ animationDelay: `${i * 0.13}s` }} cx={x} cy={y} r="7" fill="#fff" stroke="#8E4EC6" strokeWidth="3.500" />)}
    <Chip x={722} y={96} w={96} c="#8E4EC6">Outline</Chip>
    <Cursor className="a-cur" />
  </svg>
);
const OwlArt = () => (
  <svg className="hero-art owls" viewBox="0 0 912 300" aria-hidden="true">
    <rect className="a-seg s1" x="30" y="72" width="214" height="206" rx="14" fill="#3B8EEA" fillOpacity=".2" stroke="#3B8EEA" strokeWidth="3" vectorEffect="non-scaling-stroke" />
    <rect className="a-seg s2" x="560" y="72" width="322" height="206" rx="14" fill="#F5A524" fillOpacity=".2" stroke="#F5A524" strokeWidth="3" vectorEffect="non-scaling-stroke" />
    <Chip x={30} y={26} w={118} c="#3B8EEA">Speaker A</Chip><Chip x={560} y={26} w={118} c="#F5A524" dark>Speaker B</Chip>
    <g transform="translate(24 80)"><path className="a-wave" d={WAVES.a} stroke="#FFC794" strokeWidth="3.800" strokeLinecap="round" /></g>
    <g transform="translate(556 80)"><path className="a-wave" d={WAVES.b} stroke="#FFC794" strokeWidth="3.800" strokeLinecap="round" /></g>
    {g("night", 300, 62, 212)}
    <path className="a-hoot" d="M276 130 q-16 34 0 68 M536 130 q16 34 0 68" stroke="#FFAA66" strokeWidth="7" fill="none" strokeLinecap="round" />
  </svg>
);

export function Landing() {
  const { me, fail } = useApp(), nav = useNavigate();
  const { data, error } = useLoad(() => api<ProjectCard[]>("/projects"), []);
  const [all, setAll] = useState(false), [busy, setBusy] = useState("");
  const own = me.role === "owner", list = data ?? [];
  const open = (kind: "image" | "voice") => {
    const mine = list.filter((p) => p.kind === kind);
    if (own) nav(`/new/${kind}`); else if (mine.length) nav(`/p/${mine[0].id}`);
  };
  const sample = async (kind: string, voice_type?: string) => { setBusy(kind); try { nav(`/p/${(await api<{ id: number }>("/sample", { body: { kind, voice_type } })).id}`); } catch (e) { fail(e); } setBusy(""); };
  const pick = (kind: "image" | "voice", title: string, line: string, art: React.ReactNode) => {
    const has = list.some((p) => p.kind === kind);
    return (
      <section className={"pick " + kind} aria-label={title}>
        <h2>{title}</h2><p>{line}</p>
        <div className="row">
          <Btn size="big" disabled={!own && !has} onClick={() => open(kind)}>{own ? `Start with ${title.toLowerCase()}` : has ? `Open my ${kind === "image" ? "images" : "recordings"}` : "Nothing for you here yet"}</Btn>
          {own && (kind === "voice" ? <Menu button={busy === kind ? "Making it…" : "Try a sample project"} btnClass="btn big line" label="Which sample">{(close) => ([["speech", "Two people talking"], ["health", "Voice health"]] as const).map(([t, n]) => <MenuItem key={t} onClick={() => { close(); if (!busy) void sample(kind, t); }}>{n}</MenuItem>)}</Menu> : <Btn size="big" look="line" disabled={!!busy} onClick={() => void sample(kind)}>{busy === kind ? "Making it…" : "Try a sample project"}</Btn>)}
        </div>
        {art}
      </section>
    );
  };
  return (
    <>
      <Top mid={<nav aria-label="Main"><Link to="/" aria-current="page">Projects</Link>{own && <Link to="/people">People</Link>}<Link to="/tools">Tools</Link><Link to="/shortcuts">Shortcuts</Link></nav>} />
      <main className="page">
        <div className="hero"><h1 style={{ fontSize: "clamp(38px, 5vw, 76px)" }}>What are you annotating today?</h1><p>{me.role === "owner" || !list.length ? "Pick one to start." : `Welcome back, ${me.name}.`} Your files stay on {here}.</p></div>
        <div className="picks">{pick("image", "Images", "Draw boxes, outlines, masks and tags.", <CatArt />)}{pick("voice", "Voice", "Mark who spoke, when, and what they said.", <OwlArt />)}</div>
        <div className="row" style={{ margin: "34px 0 14px" }}><h2 className="grow">Recent projects</h2>{list.length > 3 && <Btn look="quiet" onClick={() => setAll(!all)}>{all ? "See fewer" : "See all projects"}</Btn>}</div>
        {error && <Problem text={error} />}
        {data && !list.length && <div className="card empty" style={{ padding: 36 }}><p>{own ? "Your projects will appear here." : "The owner has not given you any files yet."}</p></div>}
        <div className="projects">{(all ? list : list.slice(0, 3)).map((p) => <Link className="proj" key={p.id} to={`/p/${p.id}`}>
          <Mascot theme={p.kind === "image" ? "orange" : "night"} size={58} />
          <div className="grow"><strong className="semi cut" style={{ display: "block", fontSize: 18 }}>{p.name}</strong><span className="f2 small">{p.counts.done.toLocaleString()} of {plural(p.counts.all, p.kind === "image" ? "image" : "clip")} done</span><Bar label={`${p.name}: done`} value={p.counts.done / (p.counts.all || 1)} /></div>
        </Link>)}</div>
      </main>
    </>
  );
}
