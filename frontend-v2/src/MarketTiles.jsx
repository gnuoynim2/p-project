import React, { useState } from 'react';
import DragRow from './DragRow';
import forecasts from './teamForecasts.json';
import { dailyChange } from './forecastLabels';
import { StarIcon } from './icons';
import { won } from './marketData';
import { useLists } from './userLists';
import './tiles.css';

export const instruments = forecasts.map(item => {
  const last = item.rows.at(-1);
  const change = (last.actual / item.rows.at(-2).actual - 1) * 100;
  return { ...item, last, change };
}).sort((a,b) => Math.abs(b.change) - Math.abs(a.change));

// Items that moved most since the last observation, one way: up to 10, biggest move first.
const RANK_SIZE = 10;
const risers = instruments.filter(p => p.change > 0).sort((a, b) => b.change - a.change).slice(0, RANK_SIZE);
const fallers = instruments.filter(p => p.change < 0).sort((a, b) => a.change - b.change).slice(0, RANK_SIZE);

// One ranked row above the map. It is a sequence, so each entry carries its rank.
function Movers({ id, title, items, direction, empty }) {
  return (
    <section className="mt-movers">
      <h3 id={id} className="mt-movers-title">
        <span className={`fh-${direction}`} aria-hidden="true">{direction === 'up' ? '▲' : '▼'}</span>
        {title}
      </h3>
      {items.length === 0 ? <p className="mt-movers-empty">{empty}</p> : (
        <DragRow as="ol" className="mt-rank" aria-labelledby={id}>
          {items.map((p, i) => (
            <li key={p.id} className="mt-rank-item">
              <a className="mt-rank-link" href={'#forecast/item/' + p.id}>
                <span className="mt-rank-num">{i + 1}</span>
                <span className="mt-rank-name">{p.name}</span>
                <span className="mt-rank-price">{won(p.last.actual)}</span>
                <span className={`mt-rank-change fh-${direction}`}>{dailyChange(p.change).text}</span>
              </a>
            </li>
          ))}
        </DragRow>
      )}
    </section>
  );
}

// forecastIds: ids the forecast screen has a forecast for (null until the dashboard loads).
// The two ranked rows come first, the map of every item under them. Every entry and tile
// opens that item's forecast screen.
export default function MarketTiles({ forecastIds }) {
  const [filter,setFilter] = useState('전체');
  const { favorites } = useLists();
  const shown = instruments.filter(p=>filter==='전체'||(filter==='상승'?p.change>0:p.change<0));
  return <section aria-labelledby="mt-title"><h2 id="mt-title" className="fh-forecast-title">도매 시세 지도</h2>
    <p>품목을 선택하면 도매가와 모델 예측을 볼 수 있어요.</p>
    <div className="mt-movers-group">
      <Movers id="mt-risers" title="상승률 높은 순" items={risers} direction="up" empty="직전 관측일보다 오른 품목이 없어요." />
      <Movers id="mt-fallers" title="하락률 높은 순" items={fallers} direction="down" empty="직전 관측일보다 내린 품목이 없어요." />
    </div>
    <h3 className="mt-map-title">전체 품목</h3>
    <div className="fh-categories">{['전체','상승','하락'].map(f=><button className="fh-category" key={f} aria-pressed={filter===f} onClick={()=>setFilter(f)}>{f}{f==='전체' && ' '+instruments.length}</button>)}</div>
    <div className="tile-board">{shown.map(p=>{
      const values=p.rows.slice(-7).map(r=>r.actual), low=Math.min(...values), span=Math.max(...values)-low||1;
      return <a key={p.id} className={'market-tile '+(p.change>0?'gain':p.change<0?'loss':'flat')} href={'#forecast/item/'+p.id}>
        <div><b>{p.name}</b>{favorites.includes(p.id) && <span className="tile-fav"><StarIcon filled size={14}/><span className="fh-sr-only">즐겨찾기</span></span>} <small>1 kg</small>{forecastIds?.has(p.id) && <small className="connected">예측 연결</small>}</div>
        <div><strong>{won(p.last.actual)}</strong><small>{p.change>0?'▲ +':p.change<0?'▼ −':'― '}{Math.abs(p.change).toFixed(1)}%</small>
        <svg aria-hidden="true" viewBox="0 0 80 32"><polyline points={values.map((v,i)=>[2+i*12,29-25*(v-low)/span].join(',')).join(' ')}/></svg></div>
      </a>;
    })}</div><p className="fh-notes">등락은 직전 관측일과 비교한 값이에요.</p></section>;
}
