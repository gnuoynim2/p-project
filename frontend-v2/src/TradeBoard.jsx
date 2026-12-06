import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import forecasts from './teamForecasts.json';
import './tradeBoard.css';

const format = n => n.toLocaleString('ko-KR', { maximumFractionDigits: 1 });
const day = value => Date.parse(value);
const source = 'https://github.com/gnuoynim2/p-project/blob/9149ce6caeabe1f600f910e8f0196c02b3e16162/data/results_wholesale/predictions_test.csv';
function Chart({ rows, point, select }) {
  const first = rows[0], last = rows.at(-1);
  const bottom = Math.min(...rows.map(r=>Math.min(r.actual,r.low)));
  const top = Math.max(...rows.map(r=>Math.max(r.actual,r.high)));
  const step = Math.max(1, Math.ceil((top-bottom)/4));
  const min = Math.floor(bottom/step)*step;
  const max = Math.max(min+step, Math.ceil(top/step)*step);
  const ticks = Array.from({length:(max-min)/step+1},(_,i)=>min+i*step);
  const x = r => 3+94*(day(r.date)-day(first.date))/(day(last.date)-day(first.date));
  const y = price => 94-88*(price-min)/(max-min);
  const line = (data,key) => data.map(r=>[x(r),y(r[key])].join(',')).join(' ');
  function pick(event) {
    const box = event.currentTarget.getBoundingClientRect();
    const target = (event.clientX-box.left)*100/box.width;
    select(rows.reduce((best,r,i)=>Math.abs(x(r)-target)<Math.abs(x(rows[best])-target)?i:best,0));
  }
  return <div className="chart"><div className="axis">{ticks.map(v=><span key={v} style={{top:y(v)+'%'}}>{format(v)}</span>)}</div>
    <div className="plot" onPointerDown={pick}><svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="검증일별 실제 도매가와 하루 전 예측가, 80% 예측 범위">
      {ticks.map(v=><line key={v} x1="0" x2="100" y1={y(v)} y2={y(v)} className="gridline"/>)}
      <polygon points={line(rows,'high')+' '+line([...rows].reverse(),'low')} fill="#344842"/>
      <line x1={x(point)} x2={x(point)} y1="0" y2="100" className="cursor"/>
      <polyline points={line(rows,'actual')} className="actual"/><polyline points={line(rows,'price')} className="forecast"/>
    </svg><i className="marker" style={{left:x(point)+'%',top:y(point.actual)+'%'}}/></div>
    <div className="dates">{[first,rows[Math.floor(rows.length/2)],last].map(r=><span key={r.date} style={{left:x(r)+'%'}}>{r.date.slice(5).replace('-','.')}</span>)}</div></div>;
}

const tiles = forecasts.map(p=>{
  const values = p.rows.slice(-7).map(row=>row.actual);
  const price = p.rows.at(-1).actual;
  const change = (price/p.rows.at(-2).actual-1)*100;
  const low = Math.min(...values), range = Math.max(...values)-low || 1;
  return {...p,price,change,line:values.map((v,i)=>[2+i*12,27-24*(v-low)/range].join(',')).join(' ')};
}).sort((a,b)=>Math.abs(b.change)-Math.abs(a.change));

function Board() {
  const [hash,setHash] = useState(location.hash);
  useEffect(()=>{
    const sync = ()=>setHash(location.hash);
    window.addEventListener('hashchange',sync);
    return ()=>window.removeEventListener('hashchange',sync);
  },[]);
  const active = tiles.find(p=>hash==='#heatmap/item/'+p.id);
  const rows = (active ?? tiles[0]).rows;
  const [filter,setFilter] = useState('전체');
  const visible = tiles.filter(p=>filter==='전체'||(filter==='상승'?p.change>0:p.change<0));
  const [index,select] = useState(rows.length-1);
  const [qty,setQty] = useState('1');
  const point = rows[index], previous = rows[index-1];
  const change = previous ? point.actual-previous.actual : 0;
  return <><header><div className="wrap bar"><a href="#heatmap" className="brand-home"><i aria-hidden="true">▂▄▆</i>갈래말래</a><span>농축수산물 시세 예측</span></div></header>
    <main className="wrap"><div hidden={!!active} className="heat-home"><h1>도매 시세 지도</h1><p>품목을 선택해 도매가와 예측 연결 상태를 살펴보세요.</p>
    <div className="map-tools"><div className="map-filters">{['전체','상승','하락'].map(f=><button key={f} aria-pressed={filter===f} onClick={()=>setFilter(f)}>{f}{f==='전체' && ' '+tiles.length}</button>)}</div>
    <small>등락 기준　<span className="blue-dot">■</span> 하락　■ 보합　<span className="red-dot">■</span> 상승</small></div>
    <div className="heat-grid">{visible.map((p,i)=><a key={p.id} href={'#heatmap/item/'+p.id} className={'heat-cell '+(p.change>0?'rise':p.change<0?'fall':'flat')+' size-'+(i<3?'large':i<6?'medium':'small')} style={{'--intensity':Math.min(95,35+Math.abs(p.change)*10)+'%'}}>
      <div className="cell-head"><strong>{p.name}</strong><small>1 kg</small><span>예측 연결</span></div>
      <div className="cell-bottom"><div><b>{format(p.price)}원</b><small>{p.change>0?'▲ +':p.change<0?'▼ −':'— '}{Math.abs(p.change).toFixed(1)}%</small></div><svg viewBox="0 0 76 30" aria-hidden="true"><polyline points={p.line}/></svg></div>
    </a>)}</div><p className="map-note">{tiles[0].rows.at(-1).date} 실측가 기준입니다. 등락은 직전 관측일과 비교한 값입니다.</p></div>
    {active && <div className="instrument"><a className="map-back" href="#heatmap">시세 지도 보기</a><section className="quote"><div><p className="source">실제 모델 예측 / {active.series.split('|').join(' / ')}</p><h1>{active.name}</h1><p className="quote-number">{format(point.actual)}<small>원/kg</small></p>
    {previous && <p className="change">직전 관측일 대비 <b className={change>0?'up':change<0?'down':''}>{change>0?'▲':change<0?'▼':'―'} {format(Math.abs(change))}원 ({format(Math.abs(change/previous.actual*100))}%)</b></p>}</div>
    <label>검증일<select value={index} onChange={e=>select(Number(e.target.value))}>{rows.map((r,i)=><option key={r.date} value={i}>{r.date}</option>)}</select></label></section>
    <section className="desk"><div><h2>가격 흐름</h2><div className="legend"><span>━ 실제 도매가</span><span>┄ 하루 전 예측</span><span>▧ 80% 예측 범위</span></div><Chart rows={rows} point={point} select={select}/></div>
    <aside><h2>예측 내역</h2><p>{point.base} 산출</p><dl><dt>예측가</dt><dd>{format(point.price)}원/kg</dd><dt>80% 예측 범위</dt><dd>{format(point.low)} ~ {format(point.high)}원/kg</dd><dt>실제 도매가</dt><dd>{format(point.actual)}원/kg</dd></dl></aside></section>
    <section className="order"><div><h2>예상 구매 금액</h2><p>선택한 검증일의 예측가 기준</p></div><label>구매 중량 (kg)<input type="number" min="0" step="any" value={qty} onChange={e=>setQty(e.target.value)}/></label><output>{Number(qty)>0 && Number.isSafeInteger(Math.round(Number(qty)*point.price))?format(Math.round(Number(qty)*point.price))+'원':'양의 중량을 입력하세요.'}</output></section>
    <footer>LightGBM v0.4 <a href={source} target="_blank" rel="noreferrer">팀 검증 데이터 보기</a></footer></div>}</main></>;
}

createRoot(document.getElementById('root')).render(<Board/>);
