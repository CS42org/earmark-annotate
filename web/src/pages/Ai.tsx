import { useState } from "react";
import { api, here } from "../api";
import { forget, SERVICE } from "../ai";
import type { Service } from "../ai";
import { Btn, Field, Icon, Loading, Problem, Top, useApp, useLoad } from "../ui";

type Model = { id: string; name: string; sees?: boolean; hears?: boolean; price: [number, number] | null };
type Mine = { id: Service; tail: string; model: string; active: boolean; url: string; models: Model[]; lost: boolean };
type Data = { mine: Mine[]; local_url: string; local_ready: boolean; prices: string; notes: Record<Service, string> };
const ABOUT: Record<Service, string> = {
  claude: "Looks at images and checks what was written in transcripts. It cannot listen to recordings.", openai: "Looks at images. Some of its models can also listen to recordings.",
  gemini: "Looks at images and listens to recordings.", get local() { return `Uses Ollama, a free program that runs open models. Your files stay on ${here} and it costs nothing. It is slower, and it makes more mistakes.`; },
};
const KEYS: Partial<Record<Service, string>> = { claude: "https://platform.claude.com/keys/api-keys", openai: "https://platform.openai.com/api-keys", gemini: "https://aistudio.google.com/apikey" };
const price = (p: Model["price"]) => (p === null ? "price not known" : p[1] === 0 ? "" : `$${p[0]} in, $${p[1]} out`);

/** Each person connects their own account here. */
export function Connections() {
  const L = useLoad(() => api<Data>("/ai"), []), D = L.data;
  return <><Top back="/" title="AI connections" /><main className="page"><h1>AI connections</h1><p className="f2" style={{ margin: "8px 0 26px", fontSize: 18, maxWidth: 760 }}>Connect your own account, and a model can suggest labels and check finished ones. You pay the service directly. The app shows an estimate before anything is sent.</p>
    {L.error ? <Problem text={L.error} /> : !D ? <Loading /> : <ul className="smarts ais">{(Object.keys(SERVICE) as Service[]).map((s) => <One key={s} s={s} d={D} set={(d) => { forget(); L.set(d); }} />)}</ul>}
    {D && <p className="f3 small" style={{ marginTop: 18, maxWidth: 760 }}>Prices are US dollars for a million tokens, checked on {D.prices}. An image is usually between 1,000 and 5,000 tokens. The service’s own price page always counts.</p>}</main></>;
}

function One({ s, d, set }: { s: Service; d: Data; set: (d: Data) => void }) {
  const { me, ask, fail, say } = useApp(), m = d.mine.find((x) => x.id === s), own = me.role === "owner", local = s === "local";
  const [key, setKey] = useState(""), [url, setUrl] = useState(d.local_url), [busy, setBusy] = useState(false), [error, setError] = useState(""), [edit, setEdit] = useState(false), form = !m || m.lost || edit;
  const put = async (body: object, done?: string) => { setBusy(true); setError(""); try { set(await api<Data>(`/ai/${s}`, { method: "PUT", body })); setKey(""); setEdit(false); if (done) say(done); } catch (e) { if (form) setError((e as Error).message); else fail(e); } setBusy(false); };
  return <li className="card"><Icon name={local ? "computer" : "smart"} size={30} /><div className="grow col" style={{ gap: 10 }}>
    <div className="row wrap"><h2 className="grow" style={{ margin: 0 }}>{SERVICE[s]}</h2>{m && !m.lost && (m.active ? <span className="ready"><Icon name="check" size={20} w={2.6} />In use</span> : <Btn look="line" size="sm" disabled={busy} onClick={() => void put({ active: true })}>Use this one</Btn>)}</div>
    <p className="f2">{ABOUT[s]}</p>
    {m?.lost && <p className="bad small" role="alert">Your saved key can no longer be read. Paste it again.</p>}
    {form && (local && !own ? (d.local_ready ? <div><Btn size="sm" disabled={busy} onClick={() => void put({}, "Connected.")}>{busy ? "Connecting…" : "Connect"}</Btn></div> : <p className="f3 small">The owner has not connected a model here yet.</p>) :
      <form className="row wrap keyrow" onSubmit={(e) => { e.preventDefault(); void put(local ? { url } : { key: key.trim() }, "Connected."); }}>
        {local ? <Field label="Address"><input className="input" value={url} onChange={(e) => setUrl(e.target.value)} spellCheck={false} /></Field> : <Field label={`Your ${SERVICE[s]} key`}><input className="input hide-key" autoComplete="off" autoCapitalize="off" spellCheck={false} value={key} onChange={(e) => setKey(e.target.value)} /></Field>}
        <Btn type="submit" disabled={busy || (local ? !url.trim() : key.trim().length < 8)}>{busy ? "Checking…" : "Connect"}</Btn>{edit && <Btn look="quiet" onClick={() => { setEdit(false); setError(""); }}>Cancel</Btn>}</form>)}
    {error && <p className="bad small" role="alert">{error}</p>}
    {form && !local && <p className="f3 small">Checking the key is free. It is stored encrypted, and only you can use it here. <a className="link" href={KEYS[s]} target="_blank" rel="noreferrer">Get a key</a></p>}
    {m && !form && <><div className="row wrap" style={{ alignItems: "end" }}><Field label="Model"><select className="input" value={m.model} disabled={busy} onChange={(e) => void put({ model: e.target.value })}>{m.models.map((x) => <option key={x.id} value={x.id}>{[x.name, x.hears && s !== "gemini" ? "can listen" : "", x.sees === false ? "text only" : "", price(x.price)].filter(Boolean).join(", ")}</option>)}</select></Field>
      <span className="row" style={{ gap: 4 }}>{(!local || own) && <Btn look="quiet" size="sm" onClick={() => setEdit(true)}>{local ? "Change address" : "Change key"}</Btn>}<Btn look="quiet" size="sm" onClick={async () => { if (await ask({ title: `Disconnect ${SERVICE[s]}?`, body: local && own ? "Nobody in the team can use it until you connect it again. Labels and suggestions already made stay." : "Your key is deleted from this app. Labels and suggestions already made stay.", yes: "Disconnect" })) try { set(await api<Data>(`/ai/${s}`, { method: "DELETE" })); } catch (e) { fail(e); } }}>Disconnect</Btn></span></div>
      <p className="f3 small">{local ? `At ${m.url}` : `Key ending in ${m.tail}, stored encrypted`}</p></>}
    {d.notes[s] && <p className="f3 small">{d.notes[s]}</p>}</div></li>;
}
