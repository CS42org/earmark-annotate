import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, words } from "./api";
import type { Item, Status } from "./api";
import { useApp } from "./ui";

export type Kind = "box" | "poly" | "mask" | "line" | "key" | "tag" | "seg" | "flag" | "freq";
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Data = any;
export type Ann = { uid: string; kind: Kind; label_id: number | null; data: Data; text: string | null; source: string; created_by?: number | null; created_at?: string; changed_by?: number | null; changed_at?: string | null };
export type Note = { id: number; user_id: number | null; text: string; x: number | null; y: number | null; t: number | null; resolved: boolean; created_at: string };
export type Work = { item: Item; turn: number; rev: number; anns: Ann[]; comments: Note[]; events: { user_id: number | null; kind: string; at: string }[]; author_id: number | null; second: boolean; can_approve: boolean; review: boolean };
export type SaveState = "saved" | "saving" | "failed";

export const newUid = () => crypto.getRandomValues(new Uint8Array(8)).reduce((s, b) => s + b.toString(16).padStart(2, "0"), "");
export const make = (kind: Kind, label_id: number | null, data: Data, text: string | null = null, source = "person"): Ann => ({ uid: newUid(), kind, label_id, data, text, source });

let who = 0;
/** Says who is signed in (0 for nobody), so a change that waits is never saved under another name. */
export const setWho = (id: number) => { who = id; };

/** Saves one file's labels. It outlives the page, so moving on quickly never loses the last change. */
class Saver {
  static all = new Map<number, Saver>();
  private timer = 0; private want: Ann[] | null = null; private busy: Promise<void> | null = null; dead = false; private by = who;
  constructor(public id: number, public rev: number, public tell: (s: SaveState, status?: Status) => void, public lost: (e: ApiError) => void) { Saver.all.set(id, this); }
  put(a: Ann[]) { if (this.dead) return; this.want = a; this.tell("saving"); clearTimeout(this.timer); this.timer = window.setTimeout(() => void this.flush(), 350); }
  get dirty() { return !this.dead && (this.want !== null || this.busy !== null); }
  async flush(): Promise<void> {
    clearTimeout(this.timer);
    while (this.busy) await this.busy;
    if (this.want === null || this.dead || this.by !== who) return;
    const list = this.want; this.want = null;
    this.busy = this.send(list).finally(() => { this.busy = null; });
    await this.busy;
  }
  private async send(list: Ann[]) {
    try {
      const r = await api<{ rev: number; status: Status }>(`/items/${this.id}/labels`, { method: "PUT", body: { rev: this.rev, anns: list.map(({ uid, kind, label_id, data, text, source }) => ({ uid, kind, label_id, data, text, source })) } });
      this.rev = r.rev;
      if (this.want === null) this.tell("saved", r.status);
    } catch (e) {
      const x = e instanceof ApiError ? e : new ApiError(500, words(e));
      if (x.status === 401) { this.want ??= list; this.tell("failed"); return; } // kept, and sent after signing in again
      if (x.status === 0 || x.status >= 500) { this.want ??= list; this.tell("failed"); this.timer = window.setTimeout(() => void this.flush(), 3000); } else { this.dead = true; this.tell("failed"); this.lost(x); }
    }
  }
}
export const waiting = (id: number) => !!Saver.all.get(id)?.dirty;
/** Sends every waiting change. Used before leaving, locking and exporting. */
export const flushAll = () => Promise.race([Promise.all([...Saver.all.values()].filter((s) => s.dirty).map((s) => s.flush())), new Promise((r) => setTimeout(r, 4000))]);
window.addEventListener("beforeunload", (e) => { if ([...Saver.all.values()].some((s) => s.dirty)) { void flushAll(); e.preventDefault(); } });

export type Doc = {
  work: Work | null; anns: Ann[]; error: string; state: SaveState; sel: string[]; setSel: (s: string[]) => void;
  commit: (next: Ann[], together?: string) => void; edit: (uid: string | string[], d: Partial<Ann>, together?: string) => void; add: (...a: Ann[]) => void; removeSel: () => void;
  undo?: () => void; redo?: () => void; reload: () => Promise<void>; setNotes: (n: Note[]) => void; setStatus: (s: Status) => void;
};

/** One file's labels, with undo and automatic saving. */
export function useDoc(id: number, opts: { turn?: number; looking?: boolean; readOnly?: boolean } = {}): Doc {
  const { say } = useApp();
  const [work, setWork] = useState<Work | null>(null), [anns, setAnns] = useState<Ann[]>([]), [error, setError] = useState(""), [state, setState] = useState<SaveState>("saved"), [sel, setSel] = useState<string[]>([]);
  const past = useRef<Ann[][]>([]), future = useRef<Ann[][]>([]), mark = useRef<{ key?: string; at: number }>({ at: 0 }), cur = useRef<Ann[]>([]), saver = useRef<Saver | null>(null), now = useRef(id);
  const [, bump] = useState(0);
  now.current = id;
  const load = useCallback(async () => {
    try {
      await Saver.all.get(id)?.flush();
      const w = await api<Work>(`/items/${id}/work`, { params: { turn: opts.turn, looking: opts.looking } });
      if (now.current !== id) return;
      past.current = []; future.current = []; cur.current = w.anns; mark.current = { at: 0 };
      setWork(w); setAnns(w.anns); setSel([]); setError(""); setState("saved");
      saver.current = opts.readOnly ? null : new Saver(id, w.rev, (s, st) => { if (now.current === id) { setState(s); if (st) setWork((x) => (x && x.item.id === id && x.item.status !== st ? { ...x, item: { ...x.item, status: st } } : x)); } }, (e) => {
        say(e.status === 409 ? "This file changed somewhere else, so it was opened again. Please redo your last change." : e.message);
        if (now.current === id) void load();
      });
    } catch (e) { if (now.current === id) setError(words(e)); }
  }, [id, opts.turn, opts.looking, opts.readOnly]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setWork(null); setError(""); void load(); return () => { void saver.current?.flush(); }; }, [load]);

  const show = (a: Ann[]) => { cur.current = a; setAnns(a); setSel((s) => (s.every((u) => a.some((x) => x.uid === u)) ? s : s.filter((u) => a.some((x) => x.uid === u)))); saver.current?.put(a); bump((n) => n + 1); };
  const commit = useCallback((next: Ann[], together?: string) => {
    if (next === cur.current) return;
    const t = Date.now(), join = together && mark.current.key === together && t - mark.current.at < 900;
    if (!join) { past.current.push(cur.current); if (past.current.length > 200) past.current.shift(); }
    future.current = []; mark.current = { key: together, at: t }; show(next);
  }, []);
  const edit = useCallback((uid: string | string[], d: Partial<Ann>, together?: string) => commit(cur.current.map((a) => ((Array.isArray(uid) ? uid.includes(a.uid) : a.uid === uid) ? { ...a, ...d } : a)), together), [commit]);
  const add = useCallback((...a: Ann[]) => { if (a.length) { commit([...cur.current, ...a]); setSel(a.length === 1 ? [a[0].uid] : []); } }, [commit]);
  const step = (from: Ann[][], to: Ann[][]) => { const a = from.pop(); if (a) { to.push(cur.current); mark.current = { at: 0 }; show(a); } };
  return {
    work, anns, error, state, sel, setSel, commit, edit, add,
    removeSel: () => { if (sel.length) commit(cur.current.filter((a) => !sel.includes(a.uid))); },
    undo: past.current.length ? () => step(past.current, future.current) : undefined, redo: future.current.length ? () => step(future.current, past.current) : undefined,
    reload: load, setNotes: (n) => setWork((w) => (w ? { ...w, comments: n } : w)), setStatus: (s) => setWork((w) => (w ? { ...w, item: { ...w.item, status: s } } : w)),
  };
}
