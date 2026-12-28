import { useEffect, useRef } from "react";
import type { Item } from "../api";
import { Icon, Menu, MenuItem } from "../ui";
import { stamp } from "./data";
import { hz } from "./Timeline";
import { SPEEDS } from "./player";
import type { Player } from "./player";

export function PlayerBar({ item, player, range, thing, ch, setCh, top, setTop, fit, showTop }: { item: Item; player: Player; range: { a: number; b: number } | null; thing: string; ch: number | null; setCh: (c: number | null) => void; top: number; setTop: (t: number) => void; fit: () => void; showTop: boolean }) {
  const time = useRef<HTMLSpanElement>(null), full = (item.rate ?? 16000) / 2, tops = [4000, 8000, 16000].filter((t) => t < full * 0.99);
  useEffect(() => player.on((t) => { if (time.current) time.current.textContent = `${stamp(t, 1)} of ${stamp(item.duration ?? 0, 1)}`; }), [player.playing, item.id]); // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="player" role="group" aria-label="Player">
    <button type="button" className="playbtn" aria-label={player.playing ? "Pause" : "Play"} title="Space" onClick={() => player.toggle(player.loop ? range : null)}><Icon name={player.playing ? "pause" : "play"} size={26} /></button>
    <span ref={time} className="num med" style={{ fontSize: 18, minWidth: 150 }} />
    <div className="row wrap grow" style={{ justifyContent: "center", gap: 8 }}>
      <Menu up button={`Speed ${player.speed}×`} btnClass="chip" label="Speed">{(close) => SPEEDS.map((s) => <MenuItem key={s} on={s === player.speed} onClick={() => { player.setSpeed(s); close(); }}>{s}×</MenuItem>)}</Menu>
      <button type="button" className="chip" aria-pressed={player.loop} title="O" onClick={() => { player.setLoop(!player.loop); if (!player.loop && range && !player.playing) player.seek(range.a); }}>Loop{range ? " " + thing : ""}</button>
      <Menu up button={player.gain > 1 ? `Louder ${player.gain}×` : "Louder"} btnClass="chip" label="Louder">{(close) => [1, 2, 4, 8].map((g) => <MenuItem key={g} on={g === player.gain} onClick={() => { player.setGain(g); close(); }}>{g === 1 ? "As recorded" : `${g}× louder`}</MenuItem>)}</Menu>
      {(item.channels ?? 1) === 2 && <Menu up button={ch === null ? "Both sides" : ch ? "Right side" : "Left side"} btnClass="chip" label="Which side of a stereo recording">{(close) => ([[null, "Both sides"], [0, "Left side"], [1, "Right side"]] as [number | null, string][]).map(([c, n]) => <MenuItem key={n} on={c === ch} onClick={() => { setCh(c); close(); }}>{n}</MenuItem>)}</Menu>}
      {showTop && !!tops.length && <Menu up button={`Up to ${hz(Math.min(top, full))}`} btnClass="chip" label="Highest frequency shown">{(close) => [...tops, full].map((t) => <MenuItem key={t} on={t === Math.min(top, full)} onClick={() => { setTop(t); close(); }}>{hz(t)}</MenuItem>)}</Menu>}
      <button type="button" className="chip" title="0" onClick={fit}>Zoom to fit</button>
    </div>
    <span className="f3 small hint">{player.bad ? <span className="bad">This recording cannot be played</span> : "Space to play or pause"}</span>
  </div>;
}
