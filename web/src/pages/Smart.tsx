import { useEffect, useRef } from "react";
import { api, here } from "../api";
import { Bar, Btn, Icon, Loading, Problem, Top, useApp, useLoad } from "../ui";

type Model = { key: string; use: "select" | "speech"; name: string; what: string; size: number; licence: string; source: string; ready: boolean; progress?: number | null; error?: string | null };
const size = (n: number) => (n > 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.round(n / 1e6)} MB`);

export function Smart() {
  const { me, ask, fail, refresh } = useApp(), own = me.role === "owner", L = useLoad(() => (own ? api<Model[]>("/smart/models") : Promise.resolve([])), [own]), getting = L.data?.some((m) => typeof m.progress === "number"), ready = L.data?.filter((m) => m.ready).length, had = useRef<number>(undefined);
  useEffect(() => { if (!getting) return; const t = setInterval(() => void L.reload(), 800); return () => clearInterval(t); }, [getting]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (ready !== undefined && had.current !== undefined && had.current !== ready) void refresh(); had.current = ready; }, [ready]); // eslint-disable-line react-hooks/exhaustive-deps
  const act = async (m: Model, method: "POST" | "DELETE") => { try { L.set(await api<Model[]>(`/smart/models/${m.key}`, { method })); } catch (e) { fail(e); } };
  return <><Top back="/" title="Smart tools" /><main className="page"><h1>Smart tools</h1><p className="f2" style={{ margin: "8px 0 26px", fontSize: 18 }}>These run on {here}. Your files are not sent anywhere.</p>
    {!own ? <p className="f2">Only the owner can add or remove smart tools.</p> : L.error ? <Problem text={L.error} /> : !L.data ? <Loading /> : <ul className="smarts">{L.data.map((m) => <li className="card" key={m.key}><Icon name={m.use === "select" ? "smart" : "text"} size={30} /><div className="grow"><h2>{m.name}</h2><p className="f2">{m.what}</p><p className="f3 small">{size(m.size)}. {m.licence} licence. <a className="link" href={m.source} target="_blank" rel="noreferrer">Where it comes from</a></p>{m.error && <p className="bad small" role="alert">{m.error}</p>}{typeof m.progress === "number" && <div style={{ marginTop: 10, maxWidth: 420 }}><Bar value={m.progress} label={`Adding ${m.name}`} /></div>}</div>
      {m.ready ? <><span className="ready"><Icon name="check" size={20} w={2.6} />Ready</span><Btn look="quiet" size="sm" onClick={async () => { if (await ask({ title: `Remove ${m.name}?`, body: `This frees ${size(m.size)}. Labels already made stay. You can add it again later.`, yes: "Remove", danger: true })) await act(m, "DELETE"); }}>Remove</Btn></> : typeof m.progress === "number" ? <><span className="num f2">{Math.round(m.progress * 100)}%</span><Btn look="line" size="sm" onClick={() => void act(m, "DELETE")}>Stop</Btn></> : <Btn size="sm" onClick={() => void act(m, "POST")}>{m.error ? "Try again" : `Add, ${size(m.size)}`}</Btn>}</li>)}
      <li className="card"><Icon name="split" size={30} /><div className="grow"><h2>Smart split</h2><p className="f2">Finds the silences in a recording and makes the segments. It needs nothing extra.</p></div><span className="ready"><Icon name="check" size={20} w={2.6} />Ready</span></li></ul>}
    {own && <p className="f3 small" style={{ marginTop: 18 }}>If both transcription models are here, the app uses the large one.</p>}</main></>;
}
