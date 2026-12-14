'use client';
import {useMemo, useState} from 'react';
import {summarize, type Samples} from './whatIf';
import type {Race} from './types';
import bundled from './whatIfRaces.json';

export default function WhatIf({race, horse}: {race: Race; horse: number | null}) {
  const [corner, setCorner] = useState<number>();
  const [samples, setSamples] = useState<Samples>();
  const [status, setStatus] = useState<'off'|'loading'|'on'|'error'>('off');
  const [metric, setMetric] = useState<'rank'|'gap'>('rank');
  const [value, setValue] = useState(1);
  const [lane, setLane] = useState('');
  const [extra, setExtra] = useState<{key: string; data: Samples}>();
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);
  const [local, setLocal] = useState(false);
  const corners = samples?.corners ?? [];
  const point = corners.find(c => c.corner === corner) ?? corners[0];
  const valid = Number.isFinite(value) && (metric === 'gap' ? value >= 0 : Number.isInteger(value) && value >= 1 && value <= race.horses.length);
  const initial = useMemo(() => samples && point && horse !== null && status === 'on' && valid
    ? summarize(samples, point, {horse, metric, value, lane: lane === '' ? null : Number(lane)})
    : null, [samples, point, status, valid, value, horse, metric, lane]);
  const condition = {corner: point?.corner, horse: horse ?? 0, metric, value, lane: lane === '' ? null : Number(lane)};
  const key = JSON.stringify(condition);
  const fixed = extra?.key === key ? extra.data : undefined;
  const fixedPoint = fixed?.corners.find(c => c.corner === point?.corner);
  const stats = initial && fixed && fixedPoint ? summarize(fixed, fixedPoint, condition) : initial;
  async function request(k: number, rerun: boolean) {
    const id = encodeURIComponent(race.id);
    const response = local
      ? await fetch('http://127.0.0.1:8789/' + id, {method:'POST', body:JSON.stringify({k, condition:rerun ? condition : null})})
      : await fetch('/what-if/' + id + '.json');
    if (!response.ok) throw Error();
    const data: Samples = await response.json();
    const n = race.horses.length;
    if (!n || data.nums.length !== n || !race.horses.every(h => data.nums.includes(h.number)) ||
        data.finish.length !== n*k || !data.ranks.length || data.ranks.some(r => r.length !== n*k) ||
        !data.corners.length || data.corners.some(c => [c.rank,c.gap,c.lane].some(a => a.length !== n*k))) throw Error();
    return data;
  }
  async function regenerate(k: number) {
    setPending(true);
    setFailed(false);
    try {
      setExtra({key, data:await request(k,true)});
    } catch {
      setFailed(true);
    } finally {
      setPending(false);
    }
  }
  async function toggle() {
    if (status === 'on') return setStatus('off');
    if (samples) return setStatus('on');
    setStatus('loading');
    try {
      const data = await request(1000,false);
      setSamples(data);
      setStatus('on');
    } catch {
      setStatus('error');
    }
  }
  const roster = (bundled as Record<string, Record<string, string>>)[race.id];
  const available = roster && race.horses.length === Object.keys(roster).length &&
    race.horses.every(h => roster[h.number] === h.name);
  const loopback = typeof window !== 'undefined' && ['localhost','127.0.0.1'].includes(window.location.hostname);
  if (!available && !loopback) return null;
  return <div style={{maxHeight: 300, overflow: 'auto'}}>
    {status !== 'on' && status !== 'loading' && loopback &&
      <label><input type="checkbox" checked={local} onChange={e => {
        setLocal(e.target.checked); setSamples(undefined); setExtra(undefined); setStatus('off');
      }}/> ローカル再生成を使う</label>}
    <button type="button" disabled={status === 'loading' || (!available && !local)} onClick={toggle}>
      {status === 'on' ? 'What-If を閉じる' : status === 'loading' ? '集計用データ読込中' : 'What-If 条件付き分布'}
    </button>
    {status === 'error' && <small role="alert"> この出走表のサンプルを読み込めません。</small>}
    {status === 'on' && horse === null && <p>映像か隊列で馬を選ぶと、その馬の条件を指定できます。</p>}
    {status === 'on' && point && horse !== null && <>
      <p>{horse}番の{point.corner}角での条件（映像には反映されません）</p>
      <select aria-label="地点" value={point.corner} onChange={e => setCorner(Number(e.target.value))}>
        {corners.map(c => <option key={c.corner} value={c.corner}>{c.corner}角</option>)}
      </select>
      <select aria-label="条件" value={metric} onChange={e => {
        setMetric(e.target.value === 'rank' ? 'rank' : 'gap');
        setValue(e.target.value === 'rank' ? 1 : 0);
      }}>
        <option value="rank">順位 ±1頭</option><option value="gap">先頭差 ±1.5馬身</option>
      </select>
      <input aria-label="条件値" type="number" style={{width: 65}} value={Number.isFinite(value) ? value : ''}
        min={metric === 'rank' ? 1 : 0} max={metric === 'rank' ? race.horses.length : undefined}
        step={metric === 'rank' ? 1 : .5} onChange={e => setValue(e.target.valueAsNumber)}/>
      <select aria-label="進路" value={lane} onChange={e => setLane(e.target.value)}>
        <option value="">内外指定なし</option><option value="0">内</option>
        <option value="1">中</option><option value="2">外</option>
      </select>
      {!valid && <p role="alert">順位は出走頭数以内の整数、先頭差は0以上で指定してください。</p>}
      {stats && <p role="status">{fixed ? '再生成 ' : ''}{stats.count} / {fixed ? fixed.finish.length / fixed.nums.length : 1000}件 {stats.result ? '代表の通過順位と着順分布' : '50件未満のため集計できません'}</p>}
      {initial && !initial.result && local && <>
        <button type="button" disabled={pending} onClick={() => regenerate(200)}>200件でプレビュー</button>
        <button type="button" disabled={pending} onClick={() => regenerate(1000)}>1,000件で再生成</button>
        {failed && <small role="alert">再生成に失敗しました。条件とローカルサーバーを確認してください。</small>}
      </>}
      {stats?.result && <table>
        <thead><tr><th>馬番</th>{corners.map(c => <th key={c.corner}>{c.corner}角</th>)}
          <th>着順</th><th>中央50%</th><th>着順別確率（1着から順に）</th></tr></thead>
        <tbody>{stats.result.map(r => <tr key={r.number}>
          <td>{r.number}</td>{r.positions.map((p,i) => <td key={i}>{p}</td>)}
          <td>{r.finish}</td><td>{r.low}〜{r.high}</td>
          <td>{r.hist.map((v,i) => <span key={i} title={(i+1)+'着'} style={{display:'inline-block',
            padding:3, background:'rgba(36,166,136,' + v/stats.count + ')'}}>{(100*v/stats.count).toFixed(1)}%</span>)}</td>
        </tr>)}</tbody>
      </table>}
    </>}
  </div>;
}
