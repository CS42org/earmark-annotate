export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

type Opts = { method?: string; body?: unknown; form?: FormData; params?: Record<string, unknown>; background?: boolean; signal?: AbortSignal };

export const signedOut = new EventTarget();

export function url(path: string, params?: Record<string, unknown>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params ?? {})) if (v !== undefined && v !== null && v !== "" && v !== false) q.set(k, String(v));
  const s = q.toString();
  return "/api" + path + (s ? "?" + s : "");
}

const sending = new Map<string, Promise<unknown>>();
/** Asks the server. A double click asks once: the same change sent again while the first is on its way shares its answer. */
export function api<T = unknown>(path: string, o: Opts = {}): Promise<T> {
  if ((o.method ?? (o.body !== undefined ? "POST" : "GET")) === "GET" || o.form || o.signal) return ask<T>(path, o);
  const k = `${o.method} ${url(path, o.params)} ${JSON.stringify(o.body)}`, now = sending.get(k) as Promise<T> | undefined;
  if (now) return now;
  const p = ask<T>(path, o).finally(() => sending.delete(k)); sending.set(k, p); return p;
}
async function ask<T>(path: string, o: Opts): Promise<T> {
  const headers: Record<string, string> = { "x-apm": "1" };
  if (o.body !== undefined) headers["content-type"] = "application/json";
  if (o.background) headers["x-apm-background"] = "1";
  let r: Response;
  try {
    r = await fetch(url(path, o.params), {
      method: o.method ?? (o.body !== undefined || o.form ? "POST" : "GET"),
      headers,
      body: o.form ?? (o.body !== undefined ? JSON.stringify(o.body) : undefined),
      signal: o.signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, `The app is not answering. ${here === "the server" ? "Check your connection, then try again." : "Check that it is still running on the computer."}`);
  }
  if (!r.ok) {
    let msg = "Something went wrong. Please try again.";
    try {
      const d = await r.json();
      if (typeof d.detail === "string") msg = d.detail;
    } catch {
      /* keep the general message */
    }
    if (r.status === 401 && !path.startsWith("/auth/")) signedOut.dispatchEvent(new Event("out"));
    throw new ApiError(r.status, msg);
  }
  try {
    return (await r.json()) as T;
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(502, "The app sent an answer that could not be read. Reload the page and try again.");
  }
}
/** What to show a person. Anything that is not one of our own messages would only confuse. */
export const words = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong on this page. Reload it and try again.");
/** Problems that may pass by themselves, so trying again makes sense. */
export const passing = (text: string) => /^(The app is not|The app sent|Something went wrong|The database is busy|Another program is using)/.test(text);
/** Reads a remembered setting. A damaged one counts as none. */
export function remembered<T>(key: string, good: (v: unknown) => boolean, other: T): T {
  try { const v: unknown = JSON.parse(localStorage.getItem(key) ?? "null"); return good(v) ? (v as T) : other; } catch { return other; }
}

export type Role = "owner" | "reviewer" | "annotator";
export type Status = "todo" | "progress" | "review" | "done";
export type Person = { id: number; name: string; role: Role; theme: import("./art").ThemeName; active: boolean };
export type Me = Person & { match_system: boolean; keys: Record<string, string> };
/** Where the app runs, in words. The pages are the same on a computer and on a server. */
export let here = "this computer", yours = "your computer";
export const setPlace = (local: boolean) => { [here, yours] = local ? ["this computer", "your computer"] : ["the server", "your server"]; };
export type State = { setup: boolean; needs_code: boolean; local: boolean; idle_minutes: number; me: Me | null; people: Person[]; smart: { select: boolean; speech: boolean } | null };
export type Counts = Record<Status | "all", number>;
export type Label = { id: number; name: string; color: string; files: number };
export type Group = { id: number; name: string; assignee_id: number | null; count: number; labelled: number; own_files: boolean };
export type VoiceType = "speech" | "health" | "clip" | "sounds";
export type ProjectCard = {
  id: number; name: string; kind: "image" | "voice"; voice_type: VoiceType | null; draft: boolean; review: boolean; keep_groups: boolean;
  pitch: [number, number]; skeleton: { points: string[]; edges: [number, number][] } | null; opened_at: string; counts: Counts;
};
export type Project = ProjectCard & { groups: Group[]; ungrouped: number; labels: Label[] };
export type Item = {
  id: number; name: string; group_id: number | null; status: Status; width: number | null; height: number | null; duration: number | null;
  rate: number | null; channels: number | null; peaks: number[] | null; size: number; assignee_id: number | null; second_id: number | null;
  taken_at: string | null; v: string; labels: number; second?: boolean; split: string | null;
};

export const STATUS: Record<Status, string> = { todo: "To do", progress: "In progress", review: "Needs review", done: "Done" };
export const ROLE: Record<Role, string> = { owner: "Owner", reviewer: "Reviewer", annotator: "Annotator" };
export const VOICE: Record<VoiceType, [string, string]> = {
  speech: ["Speech", "Who spoke, when, and what they said"],
  health: ["Voice health", "Breathing, vowels and coughs, with pitch and loudness"],
  clip: ["Commands or emotion", "One label for each whole clip"],
  sounds: ["Other sounds", "Animals, machines, music and events"],
};
export const LABEL_COLORS = ["#3B8EEA", "#8E4EC6", "#5BB318", "#F5A524", "#E54D9C", "#12A594", "#E5484D", "#7A8594"];
export const thumb = (i: Item) => `/api/items/${i.id}/thumb?v=${i.v}`;
export const file = (i: { id: number; v: string }) => `/api/items/${i.id}/file?v=${i.v}`;
export const clock = (s: number, tenths = false) => {
  const m = Math.floor(s / 60), r = s - m * 60;
  return tenths ? `${m}:${(Math.floor(r * 10) / 10).toFixed(1).padStart(4, "0")}` : `${m}:${String(Math.floor(r)).padStart(2, "0")}`;
};
export const plural = (n: number, one: string, many = one + "s") => `${n.toLocaleString()} ${n === 1 ? one : many}`;
/** Dark text on light colours, white on dark ones. */
export const ink = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => { const c = parseInt(hex.slice(i, i + 2), 16) / 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
  const l = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return 1.05 / (l + 0.05) >= 3.2 ? "#FFFFFF" : "#16202B";
};
