import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { api, words } from "../api";
import type { Item, Project } from "../api";
import { useQueue } from "../frame";
import { Loading, Problem, Top, useLoad } from "../ui";
import { ImageWork } from "./ImageWork";
import { VoiceWork } from "./VoiceWork";

export function WorkPage() {
  const pid = Number(useParams().pid), id = Number(useParams().id), q = useQueue(pid, id);
  const p = useLoad(() => api<Project>(`/projects/${pid}`), [pid]);
  const [item, setItem] = useState<Item | null>(null), [error, setError] = useState("");
  useEffect(() => { let on = true; setError(""); setItem(null); api<Item>(`/items/${id}`).then((i) => on && setItem(i)).catch((e) => on && setError(words(e))); return () => { on = false; }; }, [id]);
  if (error || p.error) return <><Top /><Problem text={error || p.error} /></>;
  if (!p.data || !item) return <><Top /><Loading /></>;
  if (p.data.kind === "voice") return <VoiceWork project={p.data} item={item} q={q} reloadProject={p.reload} />;
  return <ImageWork project={p.data} item={item} q={q} reloadProject={p.reload} />;
}
