import { useState } from "react";
import { Link, useParams } from "react-router";
import { api, plural, ROLE } from "../api";
import type { Person, Project, Role } from "../api";
import { Bar, Btn, Dialog, Field, Icon, Loading, Mascot, Menu, MenuItem, Problem, Seg, Toggle, Top, useApp, useLoad } from "../ui";

type Work = { work: Record<string, { files: number; labelled: number; groups: string[] }>; unassigned: number; waiting: number; twice: number };
const DOES: [Role, string][] = [["owner", "Adds people, creates projects and shares out files"], ["reviewer", "Labels, and checks other people’s work"], ["annotator", "Labels the files they are given"]];
const Roles = () => <section className="card"><h2>What each role can do</h2><dl className="col" style={{ margin: "14px 0 0", gap: 12 }}>{DOES.map(([r, s]) => <div key={r}><dt className="semi">{ROLE[r]}</dt><dd className="f2" style={{ margin: 0 }}>{s}</dd></div>)}</dl></section>;

function PersonDialog({ person, onClose, done }: { person?: Person; onClose: () => void; done: () => Promise<void> }) {
  const { fail, say } = useApp(), [name, setName] = useState(person?.name ?? ""), [role, setRole] = useState<Role>(person?.role ?? "annotator"), [pw, setPw] = useState("");
  return <Dialog title={person ? `Change ${person.name}` : "Add a person"} onClose={onClose}><form className="col" style={{ gap: 18 }} onSubmit={async (e) => {
    e.preventDefault();
    try { if (person) await api(`/people/${person.id}`, { method: "PATCH", body: { name, role, ...(pw ? { password: pw } : {}) } }); else await api("/people", { body: { name, role, password: pw } }); await done(); say(person ? "Saved." : `${name} can sign in now.`); onClose(); } catch (x) { fail(x); }
  }}>
    <Field label="Name"><input className="input" autoFocus required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} /></Field>
    <div className="col" style={{ gap: 6 }}><span className="semi" style={{ fontSize: 15 }}>Role</span><Seg label="Role" value={role} set={setRole} options={[["annotator", "Annotator"], ["reviewer", "Reviewer"], ["owner", "Owner"]]} /><small className="f3 small">{DOES.find((d) => d[0] === role)![1]}</small></div>
    <Field label={person ? "New password" : "First password"} hint={person ? "Leave empty to keep the current one" : "At least 8 characters. They can change it from the top-right menu."}><input className="input" type="password" autoComplete="new-password" minLength={8} required={!person} value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
    <footer className="row" style={{ justifyContent: "flex-end" }}><Btn look="line" onClick={onClose}>Cancel</Btn><Btn type="submit">{person ? "Save" : "Add"}</Btn></footer>
  </form></Dialog>;
}
function usePeople() {
  const { refresh, ask, fail, me } = useApp(), [dlg, setDlg] = useState<Person | "new" | null>(null);
  const list = useLoad(() => api<Person[]>("/people", { params: { everyone: true } }), []);
  const done = async () => { await Promise.all([list.reload(), refresh()]); };
  const menu = (p: Person) => <Menu align="right" btnClass="icon-btn" label={`Change ${p.name}`} button={<Icon name="dots" />}>{(close) => <>
    <MenuItem onClick={() => { close(); setDlg(p); }}>Name, role or password</MenuItem>
    {p.id !== me.id && <MenuItem onClick={async () => { close(); if (p.active && !(await ask({ title: `Remove ${p.name}?`, body: "They can no longer sign in. Everything they labelled stays, with their name on it. You can bring them back later.", yes: "Remove", danger: true }))) return; try { await api(`/people/${p.id}`, { method: "PATCH", body: { active: !p.active } }); await done(); } catch (e) { fail(e); } }}>{p.active ? "Remove" : "Bring back"}</MenuItem>}
  </>}</Menu>;
  const node = dlg && <PersonDialog person={dlg === "new" ? undefined : dlg} onClose={() => setDlg(null)} done={done} />;
  return { list: list.data ?? [], add: () => setDlg("new"), menu, node };
}

export function People() {
  const { me } = useApp(), ppl = usePeople();
  if (me.role !== "owner") return <><Top /><Problem text="Only the owner can manage people" /></>;
  return <><Top back="/" title="People" /><main className="page"><div className="row" style={{ marginBottom: 20 }}><div className="grow"><h1>People</h1><p className="f2">{plural(ppl.list.filter((p) => p.active).length, "person", "people")} can sign in</p></div><Btn size="big" onClick={ppl.add}>Add a person</Btn></div>
    <div className="team"><section className="card" style={{ padding: "10px 16px" }}><table className="people-t"><thead><tr><th>Person</th><th>Role</th><th><span className="sr">Change</span></th></tr></thead><tbody>{ppl.list.map((p) => <tr key={p.id} style={{ opacity: p.active ? 1 : 0.55 }}><td><div className="row"><Mascot theme={p.theme} size={48} /><strong className="semi">{p.name}</strong>{!p.active && <span className="f3 small">Removed</span>}</div></td><td><span className="pill">{ROLE[p.role]}</span></td><td>{ppl.menu(p)}</td></tr>)}</tbody></table></section><Roles /></div>
  </main>{ppl.node}</>;
}

export function Team() {
  const pid = Number(useParams().pid), { state, me, people, fail, say } = useApp(), ppl = usePeople();
  const { data: p, error, reload } = useLoad(() => api<Project>(`/projects/${pid}`), [pid]);
  const team = useLoad(() => api<Work>(`/projects/${pid}/team`), [pid]);
  const [share, setShare] = useState(false);
  if (error || me.role !== "owner") return <><Top /><Problem text={error || "Only the owner can share out files"} /></>;
  if (!p || !team.data) return <><Top /><Loading /></>;
  const w = team.data, thing = p.kind === "image" ? "image" : "recording";
  const both = async () => { await Promise.all([reload(), team.reload()]); };
  const give = async (g: number, uid: number | null) => { try { await api(`/groups/${g}`, { method: "PATCH", body: { assignee_id: uid } }); await both(); } catch (e) { fail(e); } };
  return (
    <><Top back={`/p/${pid}`} title={p.name} sub="Team" />
      <main className="page">
        <div className="row" style={{ marginBottom: 20 }}><div className="grow"><h1>Team</h1><p className="f2">{plural(people.length, "person", "people")} can work on this project</p></div><Btn size="big" onClick={ppl.add}>Add a person</Btn></div>
        <div className="team">
          <div className="col" style={{ gap: 20 }}>
            <section className="card" style={{ padding: "10px 16px" }}><table className="people-t"><thead><tr><th>Person</th><th>Role</th><th>Files</th><th>Labelled so far</th><th><span className="sr">Change</span></th></tr></thead><tbody>
              {ppl.list.filter((x) => x.active).map((x) => { const d = w.work[x.id]; return <tr key={x.id}><td><div className="row"><Mascot theme={x.theme} size={48} /><strong className="semi">{x.name}</strong></div></td><td><span className="pill">{ROLE[x.role]}</span></td>
                <td>{d ? <><div className="med">{d.groups.length > 2 ? plural(d.groups.length, "group") : d.groups.join(" and ")}</div><div className="f2 small">{plural(d.files, thing)}</div></> : <span className="f2">{x.role === "annotator" ? "No files yet" : x.role === "reviewer" ? `${w.waiting} waiting for review` : "Every group"}</span>}</td>
                <td style={{ minWidth: 180 }}>{d && <><span className="num small">{d.labelled} of {d.files}</span><Bar value={d.labelled / d.files} label={`${x.name}: labelled`} /></>}</td><td>{ppl.menu(x)}</td></tr>; })}
            </tbody></table></section>
            <Twice p={p} />
            <Roles />
          </div>
          <section className="card col" style={{ gap: 14 }}><div><h2>Share out files</h2><p className="f2">Choose who labels each group.</p></div>
            {p.groups.map((g) => { const who = people.find((x) => x.id === g.assignee_id), cover = (g as { cover?: { id: number; v: string } }).cover; return <div className="sub row" key={g.id} style={{ padding: 12 }}>
              {p.kind === "image" && cover ? <img className="pic" alt="" src={`/api/items/${cover.id}/thumb?v=${cover.v}`} /> : <span className="pic" style={{ display: "grid", placeItems: "center", color: "var(--f3)" }}><Icon name={p.kind === "image" ? "box" : "seg"} size={30} /></span>}
              <div className="grow"><div className="semi cut">{g.name}</div><div className="f2 small">{plural(g.count, thing)}</div></div>
              <Menu align="right" btnClass="who-btn" label={`Who labels ${g.name}`} button={<>{who ? <Mascot theme={who.theme} size={34} /> : <span style={{ width: 6 }} />}{who?.name ?? (g.own_files ? "Shared" : "Nobody")}<Icon name="down" size={18} /></>}>{(close) => <>{people.map((x) => <MenuItem key={x.id} on={x.id === g.assignee_id} onClick={() => { close(); void give(g.id, x.id); }}><Mascot theme={x.theme} size={32} />{x.name}</MenuItem>)}<hr /><MenuItem on={!who && !g.own_files} onClick={() => { close(); void give(g.id, null); }}>Nobody</MenuItem></>}</Menu></div>; })}
            {!!w.unassigned && <p className="f2 small">{plural(w.unassigned, "file")} not given to anyone. Annotators cannot see them yet.</p>}
            <Btn look="quiet" style={{ alignSelf: "flex-start" }} onClick={() => setShare(true)}>Share them out evenly</Btn>
            <div className="sub row"><div className="grow"><div className="semi">Review every file</div><div className="f2 small">A file counts as done once a reviewer approves it</div></div><Toggle on={p.review} label="Review every file" set={async (v) => { try { await api(`/projects/${pid}`, { method: "PATCH", body: { review: v } }); await reload(); } catch (e) { fail(e); } }} /></div>
            <p className="f3 small">{me && (state.local ? "Sign-in shows who did what. It does not lock files on this computer." : "Everyone signs in with their name and password, from anywhere.")}</p>
          </section>
        </div>
      </main>
      {share && <Share people={people} onClose={() => setShare(false)} go={async (ids) => { try { const r = await api<{ shared: number; people: number }>(`/projects/${pid}/share`, { body: { user_ids: ids } }); await both(); setShare(false); say(`${plural(r.shared, "file")} shared between ${plural(r.people, "person", "people")}.`); } catch (e) { fail(e); } }} />}
      {ppl.node}
    </>
  );
}
function Share({ people, onClose, go }: { people: Person[]; onClose: () => void; go: (ids: number[]) => void }) {
  const [ids, setIds] = useState<number[]>(people.filter((p) => p.role === "annotator").map((p) => p.id));
  return <Dialog title="Share out evenly" onClose={onClose}><p className="f2">Files nobody has started are split between these people. Work that is already under way stays where it is.</p>
    <div className="col">{people.map((p) => <label className="row" key={p.id}><input type="checkbox" style={{ width: 20, height: 20, accentColor: "var(--ac)" }} checked={ids.includes(p.id)} onChange={(e) => setIds(e.target.checked ? [...ids, p.id] : ids.filter((x) => x !== p.id))} /><Mascot theme={p.theme} size={36} /><span className="med">{p.name}</span><span className="f3">{ROLE[p.role]}</span></label>)}</div>
    <footer><Btn look="line" onClick={onClose}>Cancel</Btn><Btn disabled={!ids.length} onClick={() => go(ids)}>Share out</Btn></footer></Dialog>;
}

type Agree = { given: number; ready: number; same: number; all: number; files: { id: number; name: string; same: number; all: number }[] };
/** Two people label the same files without seeing each other, to see how often they agree. */
function Twice({ p }: { p: Project }) {
  const { people, fail, say } = useApp(), a = useLoad(() => api<Agree>(`/projects/${p.id}/agreement`), [p.id], true), [open, setOpen] = useState(false), [who, setWho] = useState(0), [part, setPart] = useState("0.1");
  const d = a.data; if (!d) return null;
  const pc = d.all ? Math.round((d.same / d.all) * 100) : 0;
  const set = async (user_id: number | null) => { try { const r = await api<{ files: number }>(`/projects/${p.id}/twice`, { body: { user_id, share: Number(part) } }); await a.reload(); setOpen(false); say(user_id ? `${plural(r.files, "file")} will be labelled a second time.` : `${plural(r.files, "file")} released.`); } catch (e) { fail(e); } };
  return <section className="card col" style={{ gap: 14 }}><div className="row"><div className="grow"><h2>Do people agree?</h2><p className="f2">Two people label the same files without seeing each other’s work.</p></div><Btn look="line" onClick={() => setOpen(true)}>{d.given ? "Give more files" : "Set it up"}</Btn></div>
    {!!d.given && <div className="sub col" style={{ gap: 8 }}><div className="row"><span className="grow">{d.ready ? <><b className="semi">{pc}%</b> of labels match</> : "Nothing to compare yet"}</span><span className="f3 num small">{d.ready} of {plural(d.given, "file")} ready</span></div>{!!d.ready && <Bar value={pc / 100} label="Labels that match" />}</div>}
    {d.files.filter((f) => f.same < f.all).slice(0, 5).map((f) => <Link key={f.id} className="sub row" style={{ color: "inherit" }} to={`/p/${p.id}/review?file=${f.id}`}><span className="grow cut med">{f.name}</span><span className="f2 small">{f.same} of {f.all} match</span><Icon name="next" size={18} /></Link>)}
    {d.given > d.ready && <Btn look="quiet" size="sm" style={{ alignSelf: "flex-start" }} onClick={() => void set(null)}>Take back files not started</Btn>}
    {open && <Dialog title="Label some files twice" onClose={() => setOpen(false)}><p className="f2">The second person gets files from across the whole project. They start from nothing, so the comparison is fair.</p>
      <div role="radiogroup" aria-label="Second person" className="col" style={{ gap: 6 }}>{people.map((x) => <label className="row" key={x.id}><input type="radio" name="who" style={{ width: 20, height: 20, accentColor: "var(--ac)" }} checked={who === x.id} onChange={() => setWho(x.id)} /><Mascot theme={x.theme} size={36} /><span className="med">{x.name}</span><span className="f3">{ROLE[x.role]}</span></label>)}</div>
      <Seg label="How many files" value={part} set={setPart} options={[["0.05", "5%"], ["0.1", "10%"], ["0.2", "20%"], ["1", "All files"]]} />
      <footer><Btn look="line" onClick={() => setOpen(false)}>Cancel</Btn><Btn disabled={!who} onClick={() => void set(who)}>Give files</Btn></footer></Dialog>}</section>;
}
