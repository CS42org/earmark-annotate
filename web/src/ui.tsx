import { Component, cloneElement, createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { ButtonHTMLAttributes, ReactElement, ReactNode } from "react";
import { Link, useNavigate } from "react-router";
import { api, ApiError, passing, words } from "./api";
import type { Me, Person, State } from "./api";
import { ICONS, MASCOTS } from "./art";
import type { ThemeName } from "./art";

export const Mascot = ({ theme, size = 40, className }: { theme: ThemeName; size?: number; className?: string }) => (
  <svg className={className} width={size} height={size} viewBox="0 0 64 64" aria-hidden="true" dangerouslySetInnerHTML={{ __html: MASCOTS[theme] }} />
);

const EXTRA: Record<string, string> = {
  back: '<path d="M14.5 5 L7.500 12 L14.500 19"/>', next: '<path d="M9.500 5 L16.500 12 L9.500 19"/>', down: '<path d="M6 9.500 L12 15.500 L18 9.500"/>', check: '<path d="M5.500 12.500 L10 17 L18.500 7.500"/>',
  dots: '<g fill="currentColor" stroke="none"><circle cx="5.500" cy="12" r="1.800"/><circle cx="12" cy="12" r="1.800"/><circle cx="18.500" cy="12" r="1.800"/></g>', search: '<circle cx="10.500" cy="10.500" r="6"/><path d="M15 15 L20 20"/>',
  minus: '<path d="M5 12 H19"/>', plus: '<path d="M12 5 V19 M5 12 H19"/>', x: '<path d="M6 6 L18 18 M18 6 L6 18"/>', undo: '<path d="M8 5 L3.500 9.500 L8 14 M4 9.500 H14.500 A5 5 0 0 1 14.500 19.500 H9"/>', redo: '<path d="M16 5 L20.500 9.500 L16 14 M20 9.500 H9.500 A5 5 0 0 0 9.500 19.500 H15"/>',
  help: '<circle cx="12" cy="12" r="8.500"/><path d="M9.700 9.600 A2.400 2.400 0 1 1 12.800 12 Q12 12.400 12 13.400"/><circle cx="12" cy="16.300" r="1" fill="currentColor" stroke="none"/>', play: '<path d="M7 4.500 L19 12 L7 19.500 Z" fill="currentColor"/>', pause: '<path d="M8 5 V19 M16 5 V19" stroke-width="4"/>', trash: '<path d="M5 7 H19 M10 7 V4.500 H14 V7 M7 7 L8 19.500 H16 L17 7"/>', computer: '<rect x="3.500" y="5" width="17" height="11" rx="2"/><path d="M2 19.500 H22"/>', eye: '<path d="M2.500 12 C6 6 18 6 21.500 12 C18 18 6 18 2.500 12 Z"/><circle cx="12" cy="12" r="2.800"/>',
};
export const Icon = ({ name, size = 22, w = 1.8 }: { name: string; size?: number; w?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={w} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" dangerouslySetInnerHTML={{ __html: EXTRA[name] ?? ICONS[name] ?? "" }} />
);

type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { look?: "line" | "quiet" | "danger"; size?: "sm" | "big"; full?: boolean };
export const Btn = ({ look, size, full, className = "", type = "button", ...p }: BtnProps) => <button type={type} className={["btn", look, size, full && "full", className].filter(Boolean).join(" ")} {...p} />;
export const Toggle = ({ on, set, label, disabled }: { on: boolean; set: (v: boolean) => void; label: string; disabled?: boolean }) => <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} className="toggle" onClick={() => set(!on)} />;
export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactElement<{ id?: string; "aria-describedby"?: string }> }) {
  const id = useId(), own = children.props.id ?? id;
  return <div className="field"><label htmlFor={own}>{label}</label>{cloneElement(children, { id: own, "aria-describedby": hint ? id + "h" : undefined })}{hint && <small id={id + "h"} className="f3 small">{hint}</small>}</div>;
}
export const Bar = ({ value, label }: { value: number; label: string }) => <div className="bar" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value * 100)}><i style={{ width: `${Math.min(100, value * 100)}%` }} /></div>;
export const Seg = <T extends string>({ value, set, options, label }: { value: T; set: (v: T) => void; options: [T, string][]; label: string }) => (
  <div className="seg" role="group" aria-label={label}>{options.map(([k, s]) => <button type="button" key={k} aria-pressed={k === value} onClick={() => set(k)}>{s}</button>)}</div>
);
export const WaveThumb = ({ peaks, color = "var(--wave)" }: { peaks: number[] | null; color?: string }) => {
  const p = peaks ?? [], n = 48;
  const d = Array.from({ length: p.length ? n : 0 }, (_, i) => { const h = Math.max(1.2, Math.max(...p.slice(Math.floor((i * p.length) / n), Math.max(Math.floor((i * p.length) / n) + 1, Math.floor(((i + 1) * p.length) / n)))) * 44); return `M${i * 4 + 2} ${24 - h / 2}V${24 + h / 2}`; }).join("");
  return <svg viewBox={`0 0 ${n * 4} 48`} width="100%" height="100%" preserveAspectRatio="none" aria-hidden="true"><path d={d} stroke={color} strokeWidth="2.200" strokeLinecap="round" /></svg>;
};

/** A button that opens a small menu. Arrow keys move, Escape closes. */
export function Menu({ button, children, align = "left", up, className = "", label, btnClass }: { button: ReactNode; children: ReactNode | ((close: () => void) => ReactNode); align?: "left" | "right"; up?: boolean; className?: string; label?: string; btnClass?: string }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null), btn = useRef<HTMLButtonElement>(null);
  const id = useId();
  const close = useCallback(() => { setOpen(false); btn.current?.focus(); }, []);
  useEffect(() => {
    if (!open) return;
    const out = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", out, true);
    (box.current?.querySelector('[role^="menuitem"][aria-checked="true"], [role^="menuitem"]') as HTMLElement | null)?.focus();
    return () => document.removeEventListener("pointerdown", out, true);
  }, [open]);
  const keys = (e: React.KeyboardEvent) => {
    if (!open) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); return; }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") { if (e.key !== "Tab") e.stopPropagation(); return; }
    e.preventDefault(); e.stopPropagation();
    const all = [...(box.current?.querySelectorAll<HTMLElement>('[role^="menuitem"]') ?? [])];
    const i = all.indexOf(document.activeElement as HTMLElement);
    all[(i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length]?.focus();
  };
  return (
    <div className="m" ref={box} onKeyDown={keys}>
      <button type="button" ref={btn} className={btnClass} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? id : undefined} aria-label={label && typeof button === "string" ? `${button}, ${label}` : label} title={label} onClick={(e) => { e.stopPropagation(); setOpen(!open); }}>{button}</button>
      {open && <div id={id} role="menu" aria-label={label} className={"pop " + className} style={{ [align]: 0, ...(up ? {} : { top: "calc(100% + 10px)" }) }}>{typeof children === "function" ? children(close) : children}</div>}
    </div>
  );
}
export const MenuItem = ({ children, on, onClick, ...p }: { children: ReactNode; on?: boolean; onClick: () => void } & Omit<ButtonHTMLAttributes<HTMLButtonElement>, "onClick">) => (
  <button type="button" role={on === undefined ? "menuitem" : "menuitemradio"} aria-checked={on} tabIndex={-1} onClick={onClick} {...p}>{children}{on && <span className="tickend" style={{ color: "var(--ac)" }}><Icon name="check" /></span>}</button>
);

export function Dialog({ title, onClose, children, wide, locked }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean; locked?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null), id = useId();
  useLayoutEffect(() => { const d = ref.current; if (d && !d.open) d.showModal(); return () => d?.close(); }, []);
  return (
    <dialog ref={ref} className={wide ? "wide" : ""} aria-labelledby={id} onKeyDown={(e) => e.stopPropagation()} onCancel={(e) => { e.preventDefault(); if (!locked) onClose(); }} onPointerDown={(e) => { if (e.target === ref.current && !locked) onClose(); }}>
      <div className="dlg"><div className="row"><h2 id={id} className="grow">{title}</h2>{!locked && <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}><Icon name="x" /></button>}</div>{children}<p className="sr heard" role="status" /></div>
    </dialog>
  );
}

type Ask = { title: string; body: ReactNode; yes: string; danger?: boolean; type?: string };
type Toast = { id: number; text: string; action?: [string, () => void] };
type App = {
  state: State; me: Me; people: Person[]; theme: ThemeName;
  refresh: () => Promise<void>; setTheme: (t: ThemeName) => void; setMatch: (v: boolean) => void; signOut: () => Promise<void>; setMe: (m: Me) => void;
  say: (text: string, action?: [string, () => void]) => void; fail: (e: unknown) => void; ask: (a: Ask) => Promise<boolean>;
};
const Ctx = createContext<App | null>(null);
export const AppProvider = Ctx.Provider;
export const useApp = () => useContext(Ctx)!;

export function useFeedback() {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [q, setQ] = useState<(Ask & { done: (v: boolean) => void }) | null>(null);
  const [typed, setTyped] = useState("");
  const say = useCallback((text: string, action?: [string, () => void]) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.filter((x) => x.text !== text || x.action).slice(-2), { id, text, action }]); // the same message is shown once
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), action ? 9000 : 5000);
  }, []);
  const fail = useCallback((e: unknown) => { if (e instanceof ApiError && e.status === 401) return; if ((e as Error)?.name === "AbortError") return; say(words(e)); if (!(e instanceof ApiError)) console.error(e); }, [say]);
  const ask = useCallback((a: Ask) => new Promise<boolean>((done) => { setTyped(""); setQ({ ...a, done }); }), []);
  const answer = (v: boolean) => { q?.done(v); setQ(null); };
  // A window covers the page, so a new message is lifted above it, and is also put inside it for people who use a screen reader.
  const box = useRef<HTMLDivElement>(null), last = toasts[toasts.length - 1];
  useLayoutEffect(() => {
    const b = box.current; if (!b?.showPopover) return;
    b.hidePopover(); if (last) b.showPopover();
    document.querySelectorAll("dialog[open] .heard").forEach((x) => { x.textContent = last?.text ?? ""; });
  }, [last?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const node = (
    <>
      {q && <Dialog title={q.title} onClose={() => answer(false)}>
        <div className="f2">{q.body}</div>
        {q.type && <Field label={`Type "${q.type}" to confirm`}><input className="input" autoFocus value={typed} onChange={(e) => setTyped(e.target.value)} /></Field>}
        <footer><Btn look="line" onClick={() => answer(false)}>Cancel</Btn><Btn look={q.danger ? "danger" : undefined} autoFocus={!q.type} disabled={!!q.type && typed.trim() !== q.type} onClick={() => answer(true)}>{q.yes}</Btn></footer>
      </Dialog>}
      <div ref={box} popover="manual" className="toasts" role="status" aria-live="polite">{toasts.map((t) => <div className="toast" key={t.id}><span>{t.text}</span>{t.action && <button type="button" onClick={() => { t.action![1](); setToasts((x) => x.filter((y) => y.id !== t.id)); }}>{t.action[0]}</button>}</div>)}</div>
    </>
  );
  return { say, fail, ask, node };
}

export const THEMES: [ThemeName, string, string, string][] = [["orange", "Orange Cat", "#FFF8EE", "#A84304"], ["snowy", "Snowy Cat", "#FFFFFF", "#1F62A6"], ["night", "Night Owl", "#0E2841", "#62D9CB"], ["midnight", "Midnight", "#000000", "#62D9CB"], ["forest", "Forest Owl", "#10261E", "#A4E07C"], ["dusk", "Dusk Owl", "#1F1633", "#FFA07E"]];
const ROLES = { owner: "Owner", reviewer: "Reviewer", annotator: "Annotator" };

/** The only menu for people and themes. It is on every page. */
export function MeMenu() {
  const { me, setTheme, setMatch, signOut, theme, fail, say } = useApp();
  const [pw, setPw] = useState(false), nav = useNavigate();
  return (
    <>
      <Menu align="right" className="me-pop" label="You and your theme" btnClass="me-btn" button={<Mascot theme={me.theme} size={36} />}>
        {(close) => <>
          <div className="row"><Mascot theme={me.theme} size={52} /><div className="grow"><div className="semi cut" style={{ fontSize: 20 }}>{me.name}</div><div className="f2 small">{ROLES[me.role]}</div></div></div>
          <div className="row" style={{ margin: "16px 0" }}><button type="button" role="menuitem" className="btn grow" style={{ width: "auto", justifyContent: "center", padding: "0 10px" }} onClick={() => { close(); void signOut(); }}>Switch person</button><button type="button" role="menuitem" className="btn line grow" style={{ width: "auto", justifyContent: "center", padding: "0 10px" }} onClick={() => { close(); setPw(true); }}>Password</button></div>
          <hr />
          <div className="f3 small med" style={{ padding: "4px 12px" }}>Theme</div>
          {THEMES.map(([k, n, bg, ac]) => <MenuItem key={k} on={!me.match_system && theme === k} onClick={() => setTheme(k)}><Mascot theme={k} size={34} /><span>{n}</span><i className="swatch" style={{ marginLeft: "auto", marginRight: !me.match_system && theme === k ? 0 : 34, background: `linear-gradient(135deg, ${bg} 50%, ${ac} 50%)` }} /></MenuItem>)}
          <hr />
          {me.role === "owner" && <MenuItem onClick={() => { close(); nav("/smart"); }}><Icon name="computer" size={22} /><span>Smart tools</span></MenuItem>}<MenuItem onClick={() => { close(); nav("/ai"); }}><Icon name="smart" size={22} /><span>AI connections</span></MenuItem><hr />
          <div className="row" style={{ padding: "4px 12px" }}><div className="grow"><div className="med">Match my computer</div><div className="f3 small">Follows its light or dark setting</div></div><Toggle on={me.match_system} set={setMatch} label="Match my computer" /></div>
        </>}
      </Menu>
      {pw && <PasswordDialog onClose={() => setPw(false)} onSave={async (old, next) => { try { await api("/me/password", { body: { old, new: next } }); say("Your password was changed."); setPw(false); } catch (e) { fail(e); } }} />}
    </>
  );
}

function PasswordDialog({ onClose, onSave }: { onClose: () => void; onSave: (old: string, next: string) => void }) {
  const [a, setA] = useState(""), [b, setB] = useState("");
  return <Dialog title="Change your password" onClose={onClose}><form className="col" onSubmit={(e) => { e.preventDefault(); onSave(a, b); }}>
    <Field label="Current password"><input className="input" type="password" autoComplete="current-password" autoFocus value={a} onChange={(e) => setA(e.target.value)} /></Field>
    <Field label="New password" hint="At least 8 characters"><input className="input" type="password" autoComplete="new-password" value={b} onChange={(e) => setB(e.target.value)} /></Field>
    <footer className="row" style={{ justifyContent: "flex-end" }}><Btn look="line" onClick={onClose}>Cancel</Btn><Btn type="submit" disabled={!a || b.length < 8}>Change password</Btn></footer>
  </form></Dialog>;
}

export function Top({ back, title, sub, mid, children }: { back?: string; title?: string; sub?: ReactNode; mid?: ReactNode; children?: ReactNode }) {
  return (
    <header className="top">
      <div className="left">{back ? <><Link to={back} className="icon-btn" aria-label="Back" style={{ marginLeft: -10 }}><Icon name="back" /></Link><strong className="cut" style={{ fontWeight: 600, fontSize: 17 }}>{title}</strong>{sub && <span className="f2 cut">{sub}</span>}</> : <Link to="/" className="brand"><i />Earmark</Link>}</div>
      <div className="mid">{mid}</div>
      <div className="right">{children}<MeMenu /></div>
    </header>
  );
}

/** Loads data and keeps it fresh when `deps` change. With `aside`, the page works without it, so a problem is only mentioned. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[], aside = false): { data: T | undefined; error: string; reload: () => Promise<void>; set: (v: T) => void } {
  const [data, set] = useState<T>(), [error, setError] = useState("");
  const n = useRef(0), app = useApp(), have = useRef(false); have.current = data !== undefined; // what is already on the page stays there when the connection drops
  const reload = useCallback(async () => {
    const k = ++n.current;
    try { const d = await fn(); if (k === n.current) { set(d); setError(""); } } catch (e) { if (k === n.current) { if (!(e instanceof ApiError)) console.error(e); const text = words(e); if (aside || (have.current && passing(text))) app.fail(e); else setError(text); } }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { void reload(); }, [reload]);
  return { data, error, reload, set: set as (v: T) => void };
}
export const Problem = ({ text }: { text: string }) => { const { me } = useApp(); return <div className="empty"><Mascot theme={me.theme} size={110} /><h2>{text}</h2><div className="row" style={{ justifyContent: "center" }}>{passing(text) && <button type="button" className="btn" onClick={() => location.reload()}>Try again</button>}<Link className={passing(text) ? "btn line" : "btn"} to="/">Go to the first page</Link></div></div>; };
/** Keeps a fault in one page from taking the whole app away. */
export class Net extends Component<{ children: ReactNode; at: string; back: () => void }, { bad: boolean }> {
  state = { bad: false };
  static getDerivedStateFromError() { return { bad: true }; }
  componentDidCatch(e: Error) { console.error(e); }
  componentDidUpdate(p: { at: string }) { if (this.state.bad && p.at !== this.props.at) this.setState({ bad: false }); }
  render() {
    if (!this.state.bad) return this.props.children;
    return <div className="empty" role="alert"><h2>This page ran into a problem</h2><p className="f2">Your saved work is safe. Try the page again, or go back to the first page.</p><div className="row" style={{ justifyContent: "center" }}><button type="button" className="btn" onClick={() => this.setState({ bad: false })}>Try again</button><button type="button" className="btn line" onClick={this.props.back}>Go to the first page</button></div></div>;
  }
}
export const Loading = () => <div className="empty" aria-busy="true"><span className="f3">Loading…</span></div>;
