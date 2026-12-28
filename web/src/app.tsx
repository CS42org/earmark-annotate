import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Route, Routes, useLocation, useNavigate } from "react-router";
import { api, remembered, signedOut, setPlace, words } from "./api";
import type { Me, State } from "./api";
import type { ThemeName } from "./art";
import { flushAll, setWho } from "./doc";
import { Landing } from "./pages/Landing";
import { Connections } from "./pages/Ai";
import { AiReview } from "./pages/AiReview";
import { Augment } from "./pages/Augment";
import { Library } from "./pages/Library";
import { NewProject } from "./pages/NewProject";
import { Review } from "./pages/Review";
import { WorkPage } from "./pages/Work";
import { People, Team } from "./pages/Team";
import { SaveCode, Setup, SignIn } from "./pages/SignIn";
import { KeyLayer } from "./keys";
import { Smart } from "./pages/Smart";
import { ShortcutsPage, Tools } from "./pages/Tools";
import { AppProvider, Loading, Net, Problem, Top, useFeedback } from "./ui";

const LAST = "apm-last";
const dark = window.matchMedia("(prefers-color-scheme: dark)");

export function App() {
  const [state, setState] = useState<State | null>(null);
  const [down, setDown] = useState(""), [code, setCode] = useState(""), [locked, setLocked] = useState(false);
  const [sysDark, setSysDark] = useState(dark.matches);
  const fb = useFeedback(), nav = useNavigate(), loc = useLocation();
  const last = useRef(remembered<{ id: number; theme: ThemeName } | null>(LAST, (v) => typeof (v as { id?: unknown } | null)?.id === "number", null));
  const me = state?.me ?? null;
  setWho(me?.id ?? 0);

  const refresh = useCallback(async () => {
    try { const s = await api<State>("/auth/state"); setPlace(s.local); setState(s); setDown(""); } catch (e) { setDown(words(e)); }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => { const f = () => void refresh(); signedOut.addEventListener("out", f); return () => signedOut.removeEventListener("out", f); }, [refresh]);
  useEffect(() => { const f = () => setSysDark(dark.matches); dark.addEventListener("change", f); return () => dark.removeEventListener("change", f); }, []);

  const theme: ThemeName = me ? (me.match_system ? (sysDark ? "night" : "snowy") : me.theme) : (last.current?.theme ?? "orange");
  // Set before the pages draw, because the timeline reads its colours from the page while it draws.
  if (document.documentElement.dataset.theme !== theme) document.documentElement.dataset.theme = theme;
  useEffect(() => {
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", getComputedStyle(document.documentElement).getPropertyValue("--bg").trim());
    if (me) { last.current = { id: me.id, theme }; localStorage.setItem(LAST, JSON.stringify(last.current)); }
  }, [theme, me]);

  const setMe = useCallback((m: Me) => setState((s) => (s ? { ...s, me: m, people: s.people.map((p) => (p.id === m.id ? { ...p, theme: m.theme } : p)) } : s)), []);
  const signOut = useCallback(async () => {
    window.dispatchEvent(new Event("apm-before-lock"));
    await flushAll(); // lets an open editor send its last change
    try { await api("/auth/signout", { method: "POST" }); } catch { /* the sign-in page shows either way */ }
    await refresh();
  }, [refresh]);

  // Lock an unattended screen, and tell the server when someone is really here.
  const idle = state?.idle_minutes ?? 10;
  useEffect(() => {
    if (!me) return;
    let seen = Date.now(), sent = Date.now();
    const act = () => { seen = Date.now(); if (seen - sent > 45_000) { sent = seen; void api("/auth/active", { method: "POST" }).catch(() => {}); } };
    const ev = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart", "apm-active"];
    ev.forEach((e) => window.addEventListener(e, act, { passive: true }));
    const t = setInterval(() => { if (Date.now() - seen > idle * 60_000 - 5000) { setLocked(true); void signOut(); } }, 5000);
    return () => { ev.forEach((e) => window.removeEventListener(e, act)); clearInterval(t); };
  }, [me?.id, idle, signOut]); // eslint-disable-line react-hooks/exhaustive-deps

  const { say, fail, ask } = fb;
  useEffect(() => { const f = (e: PromiseRejectionEvent) => { if ((e.reason as Error)?.name !== "AbortError") fail(e.reason); }; window.addEventListener("unhandledrejection", f); return () => window.removeEventListener("unhandledrejection", f); }, [fail]);
  const patch = useCallback((body: Partial<Me>) => api<Me>("/me", { method: "PATCH", body }).then(setMe).catch(fail), [setMe, fail]);
  const ctx = useMemo(() => state && me && {
    state, me, people: state.people, theme, refresh, signOut, setMe, say, fail, ask,
    setTheme: (t: ThemeName) => { setMe({ ...me, theme: t, match_system: false }); void patch({ theme: t, match_system: false }); },
    setMatch: (v: boolean) => { setMe({ ...me, match_system: v }); void patch({ match_system: v }); },
  }, [state, me, theme, refresh, signOut, setMe, say, fail, ask, patch]);

  if (down && !state) return <div className="signin"><div><h1>The app is not answering</h1><p className="f2">{down}</p><button className="btn" onClick={() => void refresh()}>Try again</button></div></div>;
  if (!state) return <div className="late"><Loading /></div>;
  if (state.setup) return <Setup needsCode={state.needs_code} done={async (c) => { setCode(c); await refresh(); }} />;
  if (!ctx) return <SignIn state={state} locked={locked} lastId={last.current?.id} done={async (m, c) => { if (last.current && last.current.id !== m.id && loc.pathname !== "/") nav("/"); setLocked(false); if (c) setCode(c); await refresh(); }} />;
  return (
    <AppProvider value={ctx}>
      <Net at={loc.pathname} back={() => nav("/")}><Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/people" element={<People />} />
        <Route path="/new/image" element={<NewProject kind="image" />} />
        <Route path="/new/voice" element={<NewProject kind="voice" />} />
        <Route path="/p/:pid" element={<Library />} />
        <Route path="/p/:pid/team" element={<Team />} />
        <Route path="/p/:pid/ai" element={<AiReview />} />
        <Route path="/p/:pid/augment" element={<Augment />} />
        <Route path="/p/:pid/review" element={<Review />} />
        <Route path="/p/:pid/f/:id" element={<WorkPage />} />
        <Route path="/ai" element={<Connections />} />
        <Route path="/smart" element={<Smart />} />
        <Route path="/tools" element={<Tools />} />
        <Route path="/shortcuts" element={<ShortcutsPage />} />
        <Route path="*" element={<><Top /><Problem text="This page does not exist" /></>} />
      </Routes></Net>
      <KeyLayer />
      {fb.node}
      {code && <SaveCode code={code} done={() => setCode("")} />}
    </AppProvider>
  );
}
