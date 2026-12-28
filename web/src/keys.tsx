import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { api } from "./api";
import type { Me } from "./api";
import { typing } from "./lib";
import { Btn, Dialog, Icon, useApp } from "./ui";

type Where = "Both" | "Images" | "Voice" | "Review";
/** Every shortcut in the app. "keys" are the defaults; people can change them. */
export const ACTIONS: Record<string, { name: string; key: string; also?: string[]; where: Where; fixed?: boolean }> = {
  done: { name: "Mark done and go to the next file", key: "Ctrl+Enter", where: "Both" },
  prev: { name: "Previous file", key: "D", where: "Both" }, next: { name: "Next file", key: "F", where: "Both" },
  finish: { name: "Finish the shape or segment", key: "Enter", where: "Both", fixed: true }, cancel: { name: "Cancel", key: "Escape", where: "Both", fixed: true },
  undo: { name: "Undo", key: "Ctrl+Z", where: "Both" }, redo: { name: "Redo", key: "Ctrl+Shift+Z", also: ["Ctrl+Y"], where: "Both" },
  remove: { name: "Delete the selected label", key: "Delete", also: ["Backspace"], where: "Both" }, copy: { name: "Duplicate the selected label", key: "Ctrl+D", where: "Both" },
  repeat: { name: "Repeat labels from the previous file", key: "R", where: "Both" }, hide: { name: "Hide or show labels", key: "H", where: "Both" }, comment: { name: "Add a comment", key: "N", where: "Both" },
  commands: { name: "Search every command", key: "Ctrl+K", where: "Both" }, help: { name: "Show all shortcuts", key: "?", where: "Both" },
  "i.select": { name: "Select", key: "V", where: "Images" }, "i.box": { name: "Box", key: "B", where: "Images" }, "i.poly": { name: "Polygon", key: "P", where: "Images" }, "i.brush": { name: "Brush", key: "M", where: "Images" }, "i.smart": { name: "Smart select", key: "S", where: "Images" }, "i.key": { name: "Keypoints", key: "K", where: "Images" }, "i.line": { name: "Line", key: "L", where: "Images" }, "i.tag": { name: "Tags", key: "C", where: "Images" },
  "i.erase": { name: "Switch between brush and eraser", key: "E", where: "Images" }, "i.smaller": { name: "Smaller brush or smart selection", key: "[", where: "Images" }, "i.bigger": { name: "Bigger brush or smart selection", key: "]", where: "Images" },
  "i.pan": { name: "Move around the image (hold)", key: "Space", where: "Images", fixed: true }, "i.in": { name: "Zoom in", key: "+", also: ["="], where: "Images" }, "i.out": { name: "Zoom out", key: "-", where: "Images" }, "i.fit": { name: "Fit the image", key: "0", where: "Images" },
  "v.play": { name: "Play or pause", key: "Space", where: "Voice" }, "v.playsel": { name: "Play the selected segment", key: "Shift+Space", where: "Voice" }, "v.loop": { name: "Loop", key: "O", where: "Voice" }, "v.back": { name: "Back 1 second", key: "ArrowLeft", where: "Voice" }, "v.fwd": { name: "Forward 1 second", key: "ArrowRight", where: "Voice" }, "v.slower": { name: "Slower", key: ",", where: "Voice" }, "v.faster": { name: "Faster", key: ".", where: "Voice" },
  "v.select": { name: "Select", key: "V", where: "Voice" }, "v.seg": { name: "Segment", key: "B", where: "Voice" }, "v.split": { name: "Smart split", key: "S", where: "Voice" }, "v.cut": { name: "Cut at the playhead", key: "X", where: "Voice" }, "v.flag": { name: "Marker", key: "M", where: "Voice" }, "v.freq": { name: "Frequency box", key: "Q", where: "Voice" }, "v.text": { name: "Transcript", key: "T", where: "Voice" }, "v.tag": { name: "Tags", key: "C", where: "Voice" },
  "v.hear": { name: "Transcribe the selected segment", key: "W", where: "Voice" }, "v.join": { name: "Join with the next segment", key: "J", where: "Voice" }, "v.in": { name: "Zoom in", key: "+", also: ["="], where: "Voice" }, "v.out": { name: "Zoom out", key: "-", where: "Voice" }, "v.fit": { name: "Fit the recording", key: "0", where: "Voice" },
  approve: { name: "Approve, or accept a suggestion", key: "A", where: "Review" }, "i.reject": { name: "Send back, or reject (images)", key: "X", where: "Review" }, "v.reject": { name: "Send back, or reject (voice)", key: "Shift+X", where: "Review" },
};
const SHOWN: Record<string, string> = { Escape: "Esc", ArrowLeft: "←", ArrowRight: "→", ArrowUp: "↑", ArrowDown: "↓", Delete: "Del", Enter: "Enter" };
export const nice = (k: string) => k.split("+").filter((x, i, a) => x || i === a.length - 1).map((x) => (x === "" ? "+" : SHOWN[x] ?? x));
export const Key = ({ k }: { k: string }) => <span style={{ display: "inline-flex", gap: 4 }}>{(k === "+" ? ["+"] : nice(k)).map((x, i) => <kbd className="key" key={i}>{x}</kbd>)}</span>;

/** Turns a key press into text such as "Ctrl+Shift+Z". Letter keys work in any keyboard language. */
export function combo(e: KeyboardEvent): string {
  let k = e.key;
  if (k === " ") k = "Space";
  const letter = /^Key([A-Z])$/.exec(e.code)?.[1], digit = /^(?:Digit|Numpad)(\d)$/.exec(e.code)?.[1];
  if (letter && (!/^[a-z]$/i.test(k) || e.ctrlKey || e.metaKey)) k = letter;
  else if (digit && !e.shiftKey) k = digit;
  if (k.length === 1) k = k.toUpperCase();
  const shift = e.shiftKey && (k.length > 1 || /^[A-Z]$/.test(k));
  return (e.ctrlKey || e.metaKey ? "Ctrl+" : "") + (e.altKey ? "Alt+" : "") + (shift ? "Shift+" : "") + k;
}
export const keyOf = (id: string, mine: Record<string, string>) => mine[id] ?? ACTIONS[id].key;

type Handlers = Record<string, ((e?: KeyboardEvent) => void) | undefined>;
let live: { ref: { current: Handlers } }[] = [], ver = 0;
const subs = new Set<() => void>();
const changed = () => { ver++; subs.forEach((f) => f()); };

/** Gives this page its shortcuts. The same list feeds the Ctrl K search. */
export function useKeys(h: Handlers) {
  const ref = useRef(h); ref.current = h;
  useEffect(() => { const me = { ref }; live = [...live, me]; changed(); return () => { live = live.filter((x) => x !== me); changed(); }; }, []);
}
const find = (id: string) => { for (let i = live.length - 1; i >= 0; i--) { const f = live[i].ref.current[id]; if (f) return f; } return undefined; };

export function KeyLayer() {
  const { me } = useApp(), [show, setShow] = useState<"" | "help" | "commands">("");
  useKeys({ help: () => setShow("help"), commands: () => setShow("commands") });
  useEffect(() => {
    const open = (e: Event) => setShow((e as CustomEvent).detail);
    const down = (e: KeyboardEvent) => {
      if (e.defaultPrevented || document.querySelector("dialog[open]") || document.querySelector('[role="menu"]')) return;
      const c = combo(e), t = typing(e);
      if (t && !["Ctrl+Enter", "Ctrl+K"].includes(c) && c !== "Escape") return;
      if (c === "Escape" && t) { (e.target as HTMLElement).blur(); return; }
      if ((c === "Enter" || c === "Space") && (e.target as HTMLElement).closest?.("a[href], summary")) return;
      if (c === "Enter" && (e.target as HTMLElement).closest?.("button")) return;
      if (/^[1-9]$/.test(c)) { const f = find("label"); if (f) { e.preventDefault(); f(e); } return; }
      for (const id of Object.keys(ACTIONS)) {
        const a = ACTIONS[id], k = keyOf(id, me.keys);
        if (k !== c && !(me.keys[id] === undefined && a.also?.includes(c))) continue;
        const f = find(id);
        if (f) { e.preventDefault(); if (!e.repeat || ["undo", "redo", "prev", "next", "v.back", "v.fwd", "i.in", "i.out", "v.in", "v.out", "i.smaller", "i.bigger"].includes(id)) f(e); return; }
      }
    };
    window.addEventListener("keydown", down); window.addEventListener("apm-keys", open);
    return () => { window.removeEventListener("keydown", down); window.removeEventListener("apm-keys", open); };
  }, [me.keys]);
  return <>{show === "help" && <Shortcuts onClose={() => setShow("")} />}{show === "commands" && <Palette onClose={() => setShow("")} />}</>;
}
export const showKeys = (what: "help" | "commands" = "help") => window.dispatchEvent(new CustomEvent("apm-keys", { detail: what }));

function Palette({ onClose }: { onClose: () => void }) {
  const { me } = useApp(), [q, setQ] = useState(""), [i, setI] = useState(0);
  useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => ver);
  const list = Object.entries(ACTIONS).filter(([id, a]) => !["commands", "finish", "cancel", "i.pan"].includes(id) && find(id) && a.name.toLowerCase().includes(q.trim().toLowerCase()));
  const run = (id: string) => { const f = find(id); onClose(); setTimeout(() => f?.(), 30); };
  return <Dialog title="Search commands" onClose={onClose}><input className="input" autoFocus placeholder="What do you want to do?" aria-label="Search commands" value={q} onChange={(e) => { setQ(e.target.value); setI(0); }} onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); setI(Math.min(list.length - 1, i + 1)); } if (e.key === "ArrowUp") { e.preventDefault(); setI(Math.max(0, i - 1)); } if (e.key === "Enter" && list[i]) run(list[i][0]); }} />
    <div role="listbox" aria-label="Commands" style={{ maxHeight: 380, overflow: "auto", display: "grid", gap: 2 }}>{list.map(([id, a], n) => <button type="button" role="option" aria-selected={n === i} key={id} ref={(el) => { if (n === i) el?.scrollIntoView({ block: "nearest" }); }} className="row" style={{ minHeight: 44, padding: "0 14px", border: 0, borderRadius: 12, textAlign: "left", background: n === i ? "var(--so)" : "none" }} onClick={() => run(id)}><span className="grow">{a.name}</span><Key k={keyOf(id, me.keys)} /></button>)}{!list.length && <p className="f3" style={{ padding: 14 }}>No command matches.</p>}</div></Dialog>;
}

export function KeyTable() {
  const { me, setMe, say, fail } = useApp(), [edit, setEdit] = useState("");
  const save = async (keys: Record<string, string>) => { try { setMe(await api<Me>("/me", { method: "PATCH", body: { keys } })); } catch (e) { fail(e); } };
  useEffect(() => {
    if (!edit) return;
    const down = (e: KeyboardEvent) => {
      e.preventDefault(); e.stopImmediatePropagation();
      if (["Shift", "Control", "Alt", "Meta"].includes(e.key)) return;
      const c = combo(e); setEdit("");
      if (c === "Escape") return;
      if (/^(Ctrl\+)?[1-9]$/.test(c) || c === "Enter" || c === "Tab") return say("That key is already used for something fixed.");
      const a = ACTIONS[edit];
      const clash = Object.entries(ACTIONS).find(([id, b]) => id !== edit && (b.where === a.where || b.where === "Both" || a.where === "Both" || (a.where === "Review") !== (b.where === "Review")) && !(a.where !== "Review" && b.where !== "Review" && a.where !== b.where && a.where !== "Both" && b.where !== "Both") && !reviewApart(edit, id) && keyOf(id, me.keys) === c);
      if (clash) return say(`That key is used for “${clash[1].name}”. Change that one first.`);
      const keys = { ...me.keys, [edit]: c }; if (a.key === c) delete keys[edit];
      void save(keys);
    };
    window.addEventListener("keydown", down, true); return () => window.removeEventListener("keydown", down, true);
  });
  const sets = useMemo(() => (["Both", "Images", "Voice", "Review"] as Where[]).map((w) => [w, Object.entries(ACTIONS).filter(([, a]) => a.where === w)] as const), []);
  return <>
    <div style={{ columns: "340px 2", columnGap: 32 }}>{sets.map(([w, list]) => <section key={w} style={{ marginBottom: 22 }}><h3 style={{ marginBottom: 8, breakAfter: "avoid" }}>{w === "Both" ? "Everywhere" : w === "Review" ? "Checking" : w}</h3>
      {w === "Both" && <div className="row" style={{ minHeight: 40 }}><span className="grow">Choose a label</span><span className="row" style={{ gap: 4 }}><Key k="1" />to<Key k="9" /></span></div>}
      {list.map(([id, a]) => <div className="row" key={id} style={{ minHeight: 40, breakInside: "avoid" }}><span className="grow">{a.name}</span>{a.fixed ? <Key k={a.key} /> : <button type="button" className="btn quiet sm" style={{ padding: "0 4px", color: "var(--fg)", outline: edit === id ? "2.5px solid var(--ac)" : undefined }} aria-label={`Change the key for ${a.name}`} onClick={() => setEdit(edit === id ? "" : id)}>{edit === id ? <span className="small" style={{ color: "var(--ac)", padding: "0 6px" }}>Press a key</span> : <Key k={keyOf(id, me.keys)} />}</button>}</div>)}</section>)}</div>
    <div className="row"><p className="f2 small grow">Click a key to change it. Letter keys work whichever keyboard language is on.</p>{!!Object.keys(me.keys).length && <Btn look="line" size="sm" onClick={() => void save({})}>Reset all keys</Btn>}</div>
  </>;
}
// "Send back" shares X with nothing in Images, and Shift X is free in Voice, so the two never meet.
const reviewApart = (a: string, b: string) => (a.startsWith("i.") && b.startsWith("v.")) || (a.startsWith("v.") && b.startsWith("i."));

export function Shortcuts({ onClose }: { onClose: () => void }) { return <Dialog wide title="Shortcuts" onClose={onClose}><KeyTable /></Dialog>; }
export const HelpButton = () => <button type="button" className="icon-btn" aria-label="Shortcuts" title="Shortcuts (?)" onClick={() => showKeys()}><Icon name="help" /></button>;
