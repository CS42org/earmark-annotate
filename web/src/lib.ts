import { api, ApiError } from "./api";

export type Pick = { file: File; path: string };

/** Reads dropped files and whole folders, keeping their folder names. */
export async function fromDrop(dt: DataTransfer): Promise<Pick[]> {
  const entries = [...dt.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean) as FileSystemEntry[];
  if (!entries.length) return [...dt.files].map((f) => ({ file: f, path: f.name }));
  const out: Pick[] = [];
  const walk = async (e: FileSystemEntry): Promise<void> => {
    if (e.name.startsWith(".")) return;
    if (e.isFile) {
      const f = await new Promise<File | null>((ok) => (e as FileSystemFileEntry).file(ok, () => ok(null)));
      out.push({ file: f ?? new File([], e.name), path: e.fullPath.replace(/^\//, "") }); // a file that cannot be opened arrives empty, and is listed as such
      return;
    }
    const r = (e as FileSystemDirectoryEntry).createReader();
    for (;;) { // the browser gives at most 100 names at a time
      const some = await new Promise<FileSystemEntry[]>((ok) => r.readEntries(ok, () => ok([])));
      if (!some.length) break;
      for (const x of some) await walk(x);
    }
  };
  for (const e of entries) await walk(e);
  return out;
}
export const fromInput = (l: FileList | null): Pick[] => [...(l ?? [])].filter((f) => !f.name.startsWith(".")).map((f) => ({ file: f, path: f.webkitRelativePath || f.name }));

export type Sent = { added: number; same: number; skipped: { name: string; why: string }[]; label_files: string[] };

/** Sends files a few at a time, so thousands of files and slow disks both work. */
export async function sendFiles(pid: number, picks: Pick[], tick: (done: number, total: number) => void, signal?: AbortSignal, total: Sent = { added: 0, same: 0, skipped: [], label_files: [] }): Promise<Sent> {
  const batches: Pick[][] = [[]];
  let size = 0;
  for (const p of [...picks].sort((a, b) => a.path.localeCompare(b.path, undefined, { numeric: true }))) {
    const b = batches[batches.length - 1];
    if (b.length && (b.length >= 24 || size + p.file.size > 60e6)) { batches.push([p]); size = p.file.size; } else { b.push(p); size += p.file.size; }
  }
  let done = 0, next = 0;
  tick(0, picks.length);
  const post = async (b: Pick[]) => {
    const form = new FormData();
    form.append("meta", JSON.stringify(b.map((p) => ({ path: p.path, mtime: p.file.lastModified }))));
    b.forEach((p) => form.append("files", p.file, p.file.name));
    const r = await api<Sent>(`/projects/${pid}/files`, { form, signal });
    total.added += r.added; total.same += r.same; total.skipped.push(...r.skipped); total.label_files.push(...r.label_files);
  };
  /** One file that cannot be sent must not stop the rest, so a batch that fails is tried again, and then file by file. */
  const send = async (b: Pick[]) => {
    for (let tries = 0; ; tries++) {
      try { return await post(b); } catch (e) {
        if (!(e instanceof ApiError) || [401, 403, 404, 507].includes(e.status)) throw e;
        const up = e.status !== 0 || (await fetch("/api/health").then((r) => r.ok).catch(() => false));
        if (!up && tries >= 3) throw e; // the app itself is gone
        if (!up || (e.status >= 500 && tries < 1)) { await new Promise((r) => setTimeout(r, 1000 * (tries + 1))); signal?.throwIfAborted(); continue; }
        if (b.length === 1) { total.skipped.push({ name: b[0].file.name, why: e.status ? e.message : "The file could not be read. It may have been moved, renamed or changed." }); return; }
        for (const p of b) { signal?.throwIfAborted(); await send([p]); }
        return;
      }
    }
  };
  const work = async () => {
    while (next < batches.length) {
      const b = batches[next++];
      if (!b.length) continue;
      signal?.throwIfAborted();
      await send(b);
      window.dispatchEvent(new Event("apm-active"));
      done += b.length;
      tick(done, picks.length);
    }
  };
  await work(); // one batch at a time: the server checks each file against the ones before it
  return total;
}
export const typing = (e: KeyboardEvent | React.KeyboardEvent) => { const t = e.target as HTMLElement; return t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) && !["checkbox", "range", "button"].includes((t as HTMLInputElement).type); };
