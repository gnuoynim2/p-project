import React, { useState } from 'react';
import forecasts from './teamForecasts.json';
import { StarIcon } from './icons';
import { won } from './marketData';
import { useLists } from './userLists';
import './tiles.css';

export const instruments = forecasts.map(item => {
  const last = item.rows.at(-1);
  const change = (last.actual / item.rows.at(-2).actual - 1) * 100;
  return { ...item, last, change };
}).sort((a,b) => Math.abs(b.change) - Math.abs(a.change));

// forecastIds: ids the forecast screen has a forecast for (null until the dashboard loads).
// Every tile opens that item's forecast screen.
export default function MarketTiles({ forecastIds }) {
  const [filter,setFilter] = useState('전체');
  const { favorites } = useLists();
  const shown = instruments.filter(p=>filter==='전체'||(filter==='상승'?p.change>0:p.change<0));
  return <section aria-label="도매 시세 지도"><h2 className="fh-forecast-title">도매 시세 지도</h2>
    <p>품목을 선택하면 도매가와 모델 예측을 볼 수 있어요.</p>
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
