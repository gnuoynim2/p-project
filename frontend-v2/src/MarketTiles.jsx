import React, { useEffect, useMemo, useState } from 'react';
import { buildCategories } from './categories';
import DragRow from './DragRow';
import { dailyChange, dayName } from './forecastLabels';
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
        category: product.category,
        price: product.price,
        actualDate: product.actualDate ?? history.at(-1)?.date,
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

// Anchor by item offset so resizing keeps the reader near the same products.
function pageCapacity() {
  return window.matchMedia('(max-width: 700px)').matches ? 6 : 12;
}

// products: 대시보드의 품목 (예측이 있는 품목 전부). 두 순위 줄이 먼저, 그 아래 전체 품목 지도.
// 모든 줄과 칸은 그 품목의 예측 화면을 연다.
export default function MarketTiles({ products }) {
  const [categoryId,setCategoryId] = useState(() => history.state?.marketMap?.categoryId);
  const [filter,setFilter] = useState(() => history.state?.marketMap?.filter ?? '전체');
  const [offset,setOffset] = useState(() => history.state?.marketMap?.offset ?? 0);
  const [capacity,setCapacity] = useState(pageCapacity);
  useEffect(() => {
    const resize = () => setCapacity(pageCapacity());
    window.addEventListener('resize', resize);
    return () => window.removeEventListener('resize', resize);
  }, []);
  function move(nextFilter, nextOffset, nextCategoryId = current?.id) {
    setCategoryId(nextCategoryId);
    setFilter(nextFilter);
    setOffset(nextOffset);
    history.replaceState({...history.state, marketMap:{categoryId:nextCategoryId, filter:nextFilter, offset:nextOffset}}, '');
  }
  const { favorites } = useLists();
  const instruments = useMemo(() => toInstruments(products), [products]);
  const categories = useMemo(() => buildCategories(instruments), [instruments]);
  const current = categories.find(group => group.id === categoryId) ?? categories[0];
  const items = useMemo(() => [...(current?.items ?? [])].sort((a,b) => a.name.localeCompare(b.name,'ko',{numeric:true}) || a.id.localeCompare(b.id)),[current]);
  const risers = items.filter(p => p.change > 0).sort((a, b) => b.change - a.change).slice(0, RANK_SIZE);
  const fallers = items.filter(p => p.change < 0).sort((a, b) => a.change - b.change).slice(0, RANK_SIZE);
  const shown = items.filter(p=>filter==='전체'||(filter==='상승'?p.change>0:p.change<0));
  const count = Math.ceil(shown.length / capacity);
  const page = Math.min(Math.floor(offset / capacity), Math.max(0, count - 1));
  const start = page * capacity;
  const visible = shown.slice(start, start + capacity);
  return <section aria-labelledby="mt-title"><h2 id="mt-title" className="fh-forecast-title">도매 시세 지도</h2>
    <nav className="mt-groups" aria-label="농산물 분류">{categories.map(group=>
      <button type="button" key={group.id} aria-pressed={group.id===current?.id} onClick={()=>move('전체',0,group.id)}>{group.name}<small>{group.items.length}</small></button>
    )}</nav>
    <div className="mt-group-title"><h3>{current?.name ?? '품목'}</h3><small>품목·품종 가나다순 / 원/kg</small></div>
    <div className="mt-tools">
      <div className="fh-categories" role="group" aria-label="등락 필터">{['전체','상승','하락'].map(f=><button key={f} className="fh-category" aria-pressed={filter===f} onClick={()=>move(f,0)}>{f}</button>)}</div>
      <nav aria-label="시세 지도 페이지" className="mt-pager">
        <span role="status">{shown.length ? (start+1)+'–'+(start+visible.length)+' / '+shown.length+'개' : '0개'}</span>
        {count>1 && <><button type="button" disabled={page===0} onClick={()=>move(filter,start-capacity)}>이전</button>
          <span aria-label="현재 페이지">{page+1} / {count}</span>
          <button type="button" disabled={page===count-1} onClick={()=>move(filter,start+capacity)}>다음</button></>}
      </nav>
    </div>
    {shown.length===0 && <p className="mt-empty">조건에 맞는 품목이 없어요. 전체를 선택해 주세요.</p>}
    <div className="tile-board">{visible.map(p=>{
      const values=p.values.length>1?p.values:[p.price,p.price], low=Math.min(...values), span=Math.max(...values)-low||1;
      const [name,...detail] = p.name.split(/\s+/);
      return <a key={p.id} title={p.actualDate ? `${p.name} · ${dayName(p.actualDate)} 도매가` : p.name} className={'market-tile '+(p.change>0?'gain':p.change<0?'loss':'flat')} href={'#forecast/item/'+p.id}>
        <div className="mt-name"><b>{name}</b>{favorites.includes(p.id) && <span className="tile-fav"><StarIcon filled size={14}/><span className="fh-sr-only">즐겨찾기</span></span>}{detail.length>0 && <small className="mt-variety">{detail.join(' ')}</small>}</div>
        {p.actualDate && <small>{dayName(p.actualDate)} 기준</small>}
        <div className="mt-quote"><strong>{won(p.price)}</strong><small>{p.change>0?'▲ +':p.change<0?'▼ −':'― '}{Math.abs(p.change).toFixed(1)}%</small>
        <svg aria-hidden="true" viewBox="0 0 80 32"><polyline points={values.map((v,i)=>[2+i*(72/(values.length-1)),29-25*(v-low)/span].join(',')).join(' ')}/></svg></div>
      </a>;
    })}</div><details className="mt-rankings"><summary>{current?.name} 상승·하락 순위 보기</summary>
    <div className="mt-movers-group">
      <Movers id="mt-risers" title="상승률 높은 순" items={risers} direction="up" empty="직전 관측일보다 오른 품목이 없어요." />
      <Movers id="mt-fallers" title="하락률 높은 순" items={fallers} direction="down" empty="직전 관측일보다 내린 품목이 없어요." />
    </div>
    </details><p className="fh-notes">가격은 품목별 최신 조사 가격이며, 등락은 직전 관측일과 비교한 값이에요.</p></section>;
}
