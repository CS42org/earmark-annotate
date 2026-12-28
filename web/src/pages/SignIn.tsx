import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api, ROLE } from "../api";
import type { Me, State } from "../api";
import { Btn, Dialog, Field, Icon, Mascot } from "../ui";

const Brand = () => <div className="brand" style={{ position: "fixed", top: 18, left: 32 }}><i />Earmark Annotate</div>;

export function Setup({ needsCode, done }: { needsCode: boolean; done: (code: string) => void }) {
  const [name, setName] = useState(""), [pw, setPw] = useState(""), [again, setAgain] = useState(""), [code, setCode] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const go = async (e: FormEvent) => {
    e.preventDefault();
    if (pw !== again) return setErr("The two passwords are not the same.");
    setBusy(true);
    try { done((await api<{ recovery_code: string }>("/auth/setup", { body: { name, password: pw, code } })).recovery_code); } catch (x) { setErr((x as Error).message); setBusy(false); }
  };
  return (
    <main className="signin"><Brand /><div>
      <div className="row"><Mascot theme="orange" size={96} /><Mascot theme="night" size={96} /></div>
      <div><h1>Welcome</h1><p className="f2" style={{ fontSize: 20, marginTop: 10 }}>You are the owner. You can add your team after this.</p></div>
      <form className="card pw col" onSubmit={go}>
        {needsCode && <Field label="Setup code" hint="It was set on the server with APM_SETUP_CODE"><input className="input" required value={code} onChange={(e) => setCode(e.target.value)} /></Field>}
        <Field label="Your name"><input className="input" autoFocus required maxLength={60} autoComplete="username" value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Password" hint="At least 8 characters"><input className="input" type="password" required minLength={8} autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
        <Field label="Password again"><input className="input" type="password" required autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} /></Field>
        {err && <p className="bad" role="alert">{err}</p>}
        <Btn type="submit" size="big" full disabled={busy}>Start</Btn>
      </form>
    </div></main>
  );
}

export function SaveCode({ code, done }: { code: string; done: () => void }) {
  const [ok, setOk] = useState(false);
  const save = () => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([`Earmark Annotate recovery code\n\n${code}\n\nUse it on the sign-in page if you forget the owner password. It works once.\n`], { type: "text/plain" })); a.download = "Earmark Annotate recovery code.txt"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); };
  return (
    <Dialog title="Keep this recovery code" onClose={() => {}} locked>
      <p className="f2">If you forget your password, this code lets you set a new one. It works once, and it is not shown again.</p>
      <div className="card num" data-testid="code" style={{ textAlign: "center", fontSize: 24, fontWeight: 600, letterSpacing: ".04em", userSelect: "all" }}>{code}</div>
      <Btn look="line" onClick={save}>Save as a text file</Btn>
      <label className="row"><input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} style={{ width: 20, height: 20, accentColor: "var(--ac)" }} />I have kept it somewhere safe</label>
      <footer><Btn disabled={!ok} onClick={done}>Continue</Btn></footer>
    </Dialog>
  );
}

export function SignIn({ state, locked, lastId, done }: { state: State; locked: boolean; lastId?: number; done: (me: Me, code?: string) => void }) {
  const { people } = state;
  const [name, setName] = useState(() => people.find((p) => p.id === lastId)?.name ?? (people.length === 1 ? people[0].name : ""));
  const [pw, setPw] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [forgot, setForgot] = useState(false);
  const field = useRef<HTMLInputElement>(null);
  const who = people.find((p) => p.name === name);
  useEffect(() => { if (name) field.current?.focus(); }, [who?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const go = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { done((await api<{ me: Me }>("/auth/signin", { body: { name, password: pw } })).me); } catch (x) { setErr((x as Error).message); setBusy(false); setPw(""); field.current?.focus(); }
  };
  return (
    <main className="signin"><Brand /><div>
      <div><h1>Who’s labelling?</h1><p className="f2" style={{ fontSize: 20, marginTop: 10 }}>{locked ? "The app locked itself because nobody was using it. Your work is saved." : state.local ? "Pick your name to open your own files." : "Sign in to open your files."}</p></div>
      {state.local && <div className="faces" role="radiogroup" aria-label="People">
        {people.map((p) => <button type="button" key={p.id} role="radio" aria-checked={p.name === name} className="face" onClick={() => { setName(p.name); setErr(""); setPw(""); }}>
          {p.name === name && <span className="tick" style={{ color: "var(--ac)" }}><Icon name="check" size={26} w={2.6} /></span>}
          <Mascot theme={p.theme} size={104} className="m" /><strong className="semi cut" style={{ fontSize: 21, maxWidth: 170 }}>{p.name}</strong><span className="f2">{ROLE[p.role]}</span>
        </button>)}
      </div>}
      {(who || !state.local) && <form className="card pw col" onSubmit={go}>
        {!state.local && <Field label="Name"><input className="input" autoFocus autoComplete="username" value={name} onChange={(e) => setName(e.target.value)} /></Field>}
        <input type="text" autoComplete="username" value={name} readOnly hidden />
        <Field label={state.local ? `Password for ${name}` : "Password"}><input ref={field} className="input" type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
        {err && <p className="bad" role="alert">{err}</p>}
        <Btn type="submit" size="big" full disabled={busy || !pw}>Sign in</Btn>
        <p className="f2 small" style={{ textAlign: "center" }}>{!who || who.role === "owner" ? <>Forgot it? <button type="button" className="btn quiet sm" style={{ padding: "0 6px" }} onClick={() => setForgot(true)}>Use your recovery code</button></> : "Forgot it? The owner can set a new one for you."}</p>
      </form>}
      <p className="f3">The app locks after {state.idle_minutes} minutes without use, so every label stays under the right name.</p>
    </div>
      {forgot && <Forgot name={name} onClose={() => setForgot(false)} done={done} />}
    </main>
  );
}

function Forgot({ name: n, onClose, done }: { name: string; onClose: () => void; done: (me: Me, code?: string) => void }) {
  const [name, setName] = useState(n), [code, setCode] = useState(""), [pw, setPw] = useState(""), [err, setErr] = useState("");
  return <Dialog title="Set a new owner password" onClose={onClose}><form className="col" onSubmit={async (e) => { e.preventDefault(); try { const r = await api<{ me: Me; recovery_code: string }>("/auth/recover", { body: { name, code, password: pw } }); done(r.me, r.recovery_code); } catch (x) { setErr((x as Error).message); } }}>
    <Field label="Owner's name"><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></Field>
    <Field label="Recovery code"><input className="input" autoFocus value={code} onChange={(e) => setCode(e.target.value)} placeholder="ABCDE-FGHJK-LMNPQ-RSTUV" /></Field>
    <Field label="New password" hint="At least 8 characters"><input className="input" type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
    {err && <p className="bad" role="alert">{err}</p>}
    <Btn type="submit" full disabled={!code || pw.length < 8}>Set password and sign in</Btn>
  </form></Dialog>;
}
