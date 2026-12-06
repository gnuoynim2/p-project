import React, { useMemo, useState } from 'react';
import MarketTiles, { instruments } from './MarketTiles';
import ForecastChart from './ForecastChart';
import { isDemoDashboard } from './dashboardApi';
import { won } from './marketData';
import { compare, dailyChange, dayName, int, labelContext, relativeName, spanName } from './forecastLabels';

// Categories and items on the home screen, in tab order.
// The backend only has to send products with these ids. Add an id here when its model is ready.
export const CATEGORIES = [
  { id: 'agri', name: '농산', itemIds: ['cabbage', 'radish', 'onion'] },
  { id: 'livestock', name: '축산', itemIds: ['pork', 'chicken', 'beef'] },
  { id: 'fishery', name: '수산', itemIds: ['mackerel', 'squid', 'flatfish'] },
];

const PERIODS = [
  { id: 'day', label: '일별' },
  { id: 'week', label: '주별' },
  { id: 'month', label: '월별' },
];

function groupProducts(products) {
  const byId = new Map(products.map(product => [product.id, product]));
  const found = CATEGORIES
    .map(category => ({ ...category, items: category.itemIds.map(id => byId.get(id)).filter(Boolean) }))
    .filter(category => category.items.length > 0);
  // None of the ids came back (a backend with other ids): show the first three products as one group.
  return found.length ? found : [{ id: 'all', name: '전체', items: products.slice(0, 3) }];
}

function ForecastDetail({ dashboard }) {
  const categories = useMemo(() => groupProducts(dashboard.products), [dashboard]);
  const ctx = useMemo(() => labelContext(dashboard.asOf), [dashboard.asOf]);
  const [categoryId, setCategoryId] = useState(categories[0].id);
  const [picked, setPicked] = useState({}); // the item last chosen in each category
  const [period, setPeriod] = useState('day');
  const [index, setIndex] = useState(0);

  const category = categories.find(group => group.id === categoryId) ?? categories[0];
  const product = category.items.find(item => item.id === picked[category.id]) ?? category.items[0];
  const { history, forecast } = product.series[period];
  const selected = Math.min(index, forecast.length - 1);
  const point = forecast[selected];
  const answer = compare(point.price, product.price);
  const when = `${relativeName(period, point.date, selected, ctx)}, ${spanName(period, point.date, ctx)}`
    + (period === 'day' ? '' : ' 평균');

  return (
    <div className="fh-page">
      <>
        {categories.length > 1 && (
          <div className="fh-categories" role="group" aria-label="분류">
            {categories.map(group => (
              <button key={group.id} type="button" className="fh-category" aria-pressed={group.id === category.id}
                onClick={() => { setCategoryId(group.id); setIndex(0); }}>{group.name}</button>
            ))}
          </div>
        )}

        <div className="fh-items" role="group" aria-label={`${category.name} 품목`}>
          {category.items.map(item => {
            const daily = dailyChange(item.change);
            return (
              <button key={item.id} type="button" className="fh-item" aria-pressed={item.id === product.id}
                onClick={() => { setPicked(prev => ({ ...prev, [category.id]: item.id })); setIndex(0); }}>
                <span className="fh-item-name"><span>{item.name}</span></span>
                <span className="fh-item-price">{ctx.baseWord} {won(item.price)}</span>
                <span className={`fh-item-change fh-${daily.direction}`}>전일 대비 {daily.text}</span>
              </button>
            );
          })}
        </div>

        <section className="fh-forecast" aria-labelledby="fh-forecast-title">
          <div className="fh-forecast-top">
            <h2 id="fh-forecast-title" className="fh-forecast-title">{product.name} 1kg 도매가 예측</h2>
            <div className="fh-periods" role="group" aria-label="예측 단위">
              {PERIODS.filter(option=>product.series[option.id]).map(option => (
                <button key={option.id} type="button" className="fh-period" aria-pressed={option.id === period}
                  onClick={() => { setPeriod(option.id); setIndex(0); }}>{option.label}</button>
              ))}
            </div>
          </div>

          <div className="fh-answer" aria-live="polite">
            <p className="fh-answer-label">{when}</p>
            <p className="fh-answer-price">{won(point.price)}</p>
            <p className="fh-answer-text">
              {answer.direction === 'flat'
                ? `${ctx.baseWord}과 같아요.`
                : <>{ctx.baseWord}보다 <span className={`fh-answer-change fh-${answer.direction}`}>{answer.amount}</span> {answer.verb}.</>}
              {' '}예측 범위는 {int(point.low)}~{won(point.high)}이에요.
            </p>
          </div>

          <ForecastChart period={period} history={history} forecast={forecast} selected={selected}
            onSelect={setIndex} ctx={ctx} name={product.name} />

          <div className="fh-strip" role="group" aria-label="날짜별 예측">
            {forecast.map((day, i) => {
              const change = compare(day.price, product.price);
              return (
                <button key={day.date} type="button" className="fh-day" aria-pressed={i === selected} onClick={() => setIndex(i)}>
                  <span className="fh-day-rel">{relativeName(period, day.date, i, ctx)}</span>
                  <span className="fh-day-date">{spanName(period, day.date, ctx)}</span>
                  <span className="fh-day-price">{won(day.price)}</span>
                  <span className={`fh-day-change fh-${change.direction}`}>
                    {change.direction === 'flat' ? `${ctx.baseShort}과 같음` : `${ctx.baseShort}보다 ${change.percent}`}
                  </span>
                </button>
              );
            })}
          </div>
        </section>

        <div className="fh-notes">
          <p>가격은 도매가를 1kg으로 환산한 값이에요.</p>
          <p>예측 범위는 모델이 예상한 가격의 폭이고, 실제 가격은 이 범위를 벗어날 수 있어요.</p>
          {Number.isFinite(product.mape) && <p>최근 예측의 평균 오차는 {product.mape.toFixed(1)}%예요.</p>}
          {typeof dashboard.source === 'string' && dashboard.source !== '' && <p>도매가 출처: {dashboard.source}</p>}
        </div>
      </>
    </div>
  );
}

export default function ForecastHome({dashboard,map=false}) {
  const asOf = map ? instruments[0].last.date : dashboard.asOf;
  return <div className="fh-page">
      <header className="fh-header">
        <div className="fh-header-inner">
          <span className="fh-logo" aria-hidden="true"><i /><i /><i /></span>
          <span className="fh-brand">갈래말래</span>
          <h1 className="fh-service">농축수산물 시세 예측</h1>
          <p className="fh-asof">
            {!map && !dashboard.validation && isDemoDashboard() && <span className="fh-demo">예시 데이터</span>}
            <time dateTime={asOf}>{dayName(asOf)} 도매가 기준</time>
          </p>
        </div>
      </header>

<main className="fh-main"><nav className="market-nav" aria-label="화면 선택"><a href="#heatmap" aria-current={map?'page':undefined}>시세 지도</a><a href="#forecast" aria-current={!map && !dashboard.validation?'page':undefined}>농축수산물 예측</a></nav>{map?<MarketTiles/>:<ForecastDetail dashboard={dashboard}/>}</main></div>;
}
