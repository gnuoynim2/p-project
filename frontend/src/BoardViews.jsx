import React, { useLayoutEffect, useRef, useState } from 'react';
import { percent, won, shortDate } from './marketData';
import { isDemoDashboard } from './dashboardApi';

export function Delta({ value }) {
  const direction = value > 0 ? 'rising' : value < 0 ? 'falling' : 'steady';
  return <span className={'delta ' + direction}>{value > 0 ? '▲' : value < 0 ? '▼' : '―'} {percent(value)}</span>;
}

export function Favorite({ product, favorites, toggle }) {
  const active = favorites.includes(product.id);
  return <button className="favorite" aria-label={product.name + ' 즐겨찾기'} aria-pressed={active} onClick={() => toggle(product.id)}>{active ? '★' : '☆'}</button>;
}

function Sparkline({ product }) {
  const ref = useRef(null);
  useLayoutEffect(() => {
    const canvas = ref.current;
    const width = 100, height = 32, ratio = window.devicePixelRatio || 1;
    canvas.width = width * ratio;
    canvas.height = height * ratio;
    const ctx = canvas.getContext('2d');
    ctx.scale(ratio, ratio);
    const prices = product.series.day.history.slice(-7).map(point => point.price);
    const low = Math.min(...prices), range = Math.max(...prices) - low;
    const points = prices.map((value, index) => [2 + index * (width - 4) / (prices.length - 1), range ? height - 3 - (value - low) / range * (height - 6) : height / 2]);
    ctx.beginPath();
    points.forEach(([x, y]) => ctx.lineTo(x, y));
    ctx.strokeStyle = '#ffffffbf';
    ctx.lineWidth = 1.65;
    ctx.lineJoin = 'round';
    ctx.stroke();
  }, [product]);
  return <canvas ref={ref} className="sparkline" aria-hidden="true" />;
}

export function News({ dashboard, product }) {
  const articles = (Array.isArray(dashboard.news) ? dashboard.news : [])
    .filter(article => typeof article?.title === 'string' && (!product || (Array.isArray(article.productIds) && article.productIds.includes(product.id)))).slice(0,3);
  return <section className="news-section">
    <div className="subheading"><h2>{product ? product.name + ' 관련 뉴스' : '농산물 관련 뉴스'}</h2>{isDemoDashboard() && <small>예시 뉴스</small>}</div>
    {articles.length === 0 ? <p className="empty">등록된 관련 뉴스가 없습니다.</p> : articles.map((article,i) =>
      <details className="news-row" key={article.id ?? i}><summary><span>{article.source || '관련 소식'}</span><strong>{article.title}</strong><time>{article.date?.slice(5).replace('-','.')}</time></summary>
        <div>{article.summary}<span>{typeof article.url === 'string' && /^https?:\/\//i.test(article.url) && <a href={article.url} target="_blank" rel="noreferrer">기사 원문 ↗</a>}</span></div>
      </details>)}
  </section>;
}

export function Heatmap({ dashboard }) {
  const [filter, setFilter] = useState('전체');
  const sorted = [...dashboard.products].sort((a,b) => Math.abs(b.change) - Math.abs(a.change));
  const products = sorted.filter(p => filter === '전체' || (filter === '상승' ? p.change > 0 : p.change < 0));
  const groups = [];
  let start = 0;
  for (const size of [3, 3, 4]) {
    if (start < products.length) groups.push(products.slice(start, start + size));
    start += size;
  }
  for (; start < products.length; start += 4) groups.push(products.slice(start, start + 4));
  return <>
    <div className="title-line"><div><h1>도매 시세 지도</h1><p>품목을 선택하면 실제 가격과 예측 그래프를 볼 수 있습니다.</p></div></div>
    <section className="heat-section" aria-label="품목별 시세 히트맵">
      <div className="heat-toolbar"><div className="segments">{['전체','상승','하락'].map(label => <button key={label} aria-pressed={filter === label} onClick={() => setFilter(label)}>{label}{label === '전체' && <small>{sorted.length}</small>}</button>)}</div>
        <span className="map-key">전일 대비 <i className="blue-key"/>하락 <i className="flat-key"/>보합 <i className="red-key"/>상승</span>
      </div>
      <div className="mosaic">
        {groups.map((row,i) => <div className={'mosaic-row tier-' + Math.min(i,2)} key={i}>
          {row.map(p => {
            const color = p.change === 0 ? 'flat' : p.change > 0 ? 'red' : 'blue';
            const depth = Math.abs(p.change) >= 4 ? 'strong' : Math.abs(p.change) >= 2 ? 'medium' : 'soft';
            return <a className={'tile ' + color + ' ' + depth} key={p.id} href={'#heatmap/item/' + encodeURIComponent(p.id)}>
              <div className="tile-heading"><b>{p.name}</b><small>{p.kg} kg</small><span aria-hidden="true">↗</span></div>
              <div className="tile-body"><div><strong>{won(p.price)}</strong><span>{p.change > 0 ? '▲' : p.change < 0 ? '▼' : '―'} {percent(p.change)}</span></div><Sparkline product={p}/></div>
            </a>;
          })}
        </div>)}
        {products.length === 0 && <p className="empty">해당하는 품목이 없습니다.</p>}
      </div>
    </section>
    <News dashboard={dashboard}/>
  </>;
}

export function Predictions({ products, date, period, favorites, toggle, base }) {
  return <div className="prediction-list">
    <div className="predict-row list-label" aria-hidden="true"><span>품목 · 기준 중량</span><span>현재가</span><span>{shortDate(date)} 예측가</span><span>현재가 대비</span><span>관심</span></div>
    {products.map(product => {
      const point = product.series[period].forecast.find(entry => entry.date === date);
      return <div className="predict-row" key={product.id}>
        <a className="item-name" href={base + '/item/' + encodeURIComponent(product.id)}>{product.name}<small>{product.kg} kg</small></a>
        <span className="current-cell">{won(product.price)}</span><strong aria-label={'예측가 ' + (point ? won(point.price) : '없음')}>{point ? won(point.price) : '—'}</strong>
        <span>{point ? <Delta value={(point.price/product.price-1)*100}/> : '—'}</span><Favorite {...{product,favorites,toggle}}/>
      </div>;
    })}
  </div>;
}
