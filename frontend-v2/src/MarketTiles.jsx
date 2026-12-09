import React, { useState } from 'react';
import forecasts from './teamForecasts.json';
import { StarIcon } from './icons';
import { useLists } from './userLists';
import './tiles.css';

export const instruments = forecasts.map(item => {
  const last = item.rows.at(-1);
  const change = (last.actual / item.rows.at(-2).actual - 1) * 100;
  return { ...item, last, change };
}).sort((a,b) => Math.abs(b.change) - Math.abs(a.change));

export function validationDashboard(item) {
  const {last,rows} = item;
  const history = rows.filter(r=>r.date <= last.base).map(r=>({date:r.date,price:r.actual}));
  const basePrice = history.at(-1).price;
  return { asOf:last.base, validation:true, source:'팀 도매가 모델 검증 자료', products:[{
    id:item.id, name:item.name, price:basePrice, change:(basePrice/history.at(-2).price-1)*100,
    series:{day:{history,forecast:[last]}}
  }] };
}

export default function MarketTiles() {
  const [filter,setFilter] = useState('전체');
  const { favorites } = useLists();
  const shown = instruments.filter(p=>filter==='전체'||(filter==='상승'?p.change>0:p.change<0));
  return <section aria-label="도매 시세 지도"><h2 className="fh-forecast-title">도매 시세 지도</h2>
    <p>품목을 선택하면 도매가와 모델 예측을 볼 수 있어요.</p>
    <div className="fh-categories">{['전체','상승','하락'].map(f=><button className="fh-category" key={f} aria-pressed={filter===f} onClick={()=>setFilter(f)}>{f}{f==='전체' && ' '+instruments.length}</button>)}</div>
    <div className="tile-board">{shown.map(p=>{
      const values=p.rows.slice(-7).map(r=>r.actual), low=Math.min(...values), span=Math.max(...values)-low||1;
      return <a key={p.id} className={'market-tile '+(p.change>0?'gain':p.change<0?'loss':'flat')} href={'#heatmap/item/'+p.id}>
        <div><b>{p.name}</b>{favorites.includes(p.id) && <span className="tile-fav"><StarIcon filled size={14}/><span className="fh-sr-only">즐겨찾기</span></span>} <small>1 kg</small><small className="connected">예측 연결</small></div>
        <div><strong>{p.last.actual.toLocaleString('ko-KR')}원</strong><small>{p.change>0?'▲ +':p.change<0?'▼ −':'― '}{Math.abs(p.change).toFixed(1)}%</small>
        <svg aria-hidden="true" viewBox="0 0 80 32"><polyline points={values.map((v,i)=>[2+i*12,29-25*(v-low)/span].join(',')).join(' ')}/></svg></div>
      </a>;
    })}</div><p className="fh-notes">등락은 직전 관측일과 비교한 값이에요.</p></section>;
}
