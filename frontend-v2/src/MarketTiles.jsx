import React, { useMemo, useState } from 'react';
import DragRow from './DragRow';
import { dailyChange } from './forecastLabels';
import { StarIcon } from './icons';
import { won } from './marketData';
import { useLists } from './userLists';
import './tiles.css';

// 시세 지도의 품목: 예측 화면과 같은 대시보드 자료(1kg 환산 뒤)에서 만든다.
// price = 기준일 도매가, change = 직전 관측일 대비 %, values = 최근 7개 관측 가격(작은 선 그래프).
export function toInstruments(products) {
  return products
    .map(product => {
      const history = product.series?.day?.history ?? [];
      return {
        id: product.id,
        name: product.name,
        price: product.price,
        change: Number(product.change) || 0,
        values: history.slice(-7).map(point => point.price),
      };
    })
    .sort((a, b) => Math.abs(b.change) - Math.abs(a.change));
}

// Items that moved most since the last observation, one way: up to 10, biggest move first.
const RANK_SIZE = 10;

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
                <span className="mt-rank-price">{won(p.price)}</span>
                <span className={`mt-rank-change fh-${direction}`}>{dailyChange(p.change).text}</span>
              </a>
            </li>
          ))}
        </DragRow>
      )}
    </section>
  );
}

// products: 대시보드의 품목 (예측이 있는 품목 전부). 두 순위 줄이 먼저, 그 아래 전체 품목 지도.
// 모든 줄과 칸은 그 품목의 예측 화면을 연다.
export default function MarketTiles({ products }) {
  const [filter,setFilter] = useState('전체');
  const { favorites } = useLists();
  const instruments = useMemo(() => toInstruments(products), [products]);
  const risers = instruments.filter(p => p.change > 0).sort((a, b) => b.change - a.change).slice(0, RANK_SIZE);
  const fallers = instruments.filter(p => p.change < 0).sort((a, b) => a.change - b.change).slice(0, RANK_SIZE);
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
      const values=p.values.length>1?p.values:[p.price,p.price], low=Math.min(...values), span=Math.max(...values)-low||1;
      return <a key={p.id} className={'market-tile '+(p.change>0?'gain':p.change<0?'loss':'flat')} href={'#forecast/item/'+p.id}>
        <div><b>{p.name}</b>{favorites.includes(p.id) && <span className="tile-fav"><StarIcon filled size={14}/><span className="fh-sr-only">즐겨찾기</span></span>} <small>1 kg</small></div>
        <div><strong>{won(p.price)}</strong><small>{p.change>0?'▲ +':p.change<0?'▼ −':'― '}{Math.abs(p.change).toFixed(1)}%</small>
        <svg aria-hidden="true" viewBox="0 0 80 32"><polyline points={values.map((v,i)=>[2+i*(72/(values.length-1)),29-25*(v-low)/span].join(',')).join(' ')}/></svg></div>
      </a>;
    })}</div><p className="fh-notes">등락은 직전 관측일과 비교한 값이에요.</p></section>;
}
