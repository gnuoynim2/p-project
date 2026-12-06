import React from 'react';
import { periods, won } from './marketData';

const weekdays = ['일', '월', '화', '수', '목', '금', '토'];
const fullDate = new Intl.DateTimeFormat('ko-KR', { month: 'long', day: 'numeric', weekday: 'long', timeZone: 'UTC' });
function utcDate(date) {
  return new Date(date + 'T00:00:00Z');
}

export default function BuyingCalendar({ product, asOf, period, setPeriod, index, setIndex, children }) {
  const { history, forecast } = product.series[period];
  const point = forecast[index];
  const month = point.date.slice(0, 7);
  const monthStart = utcDate(month + '-01');
  const dayCount = new Date(Date.UTC(monthStart.getUTCFullYear(), monthStart.getUTCMonth() + 1, 0)).getUTCDate();
  const months = [...new Set(forecast.map(entry => entry.date.slice(0, 7)))];
  const currentMonth = months.indexOf(month);
  const actualPrices = new Map(history.map(entry => [entry.date, entry.price]));
  const predictions = new Map(forecast.map((entry, i) => [entry.date, i]));
  const lowest = Math.min(...forecast.map(entry => entry.price));
  function moveMonth(offset) {
    const next = months[currentMonth + offset];
    setIndex(forecast.findIndex(entry => entry.date.startsWith(next)));
  }
  return <div className="calendar-layout">
    <section className="calendar-sheet">
      <div className="calendar-heading">
        <div><small>{monthStart.getUTCFullYear()}년</small><h2>{monthStart.getUTCMonth() + 1}월</h2></div>
        <div className="month-arrows"><button aria-label="이전 예측 월" disabled={currentMonth === 0} onClick={() => moveMonth(-1)}>‹</button><button aria-label="다음 예측 월" disabled={currentMonth === months.length - 1} onClick={() => moveMonth(1)}>›</button></div>
      </div>
      <div className="calendar-toolbar">
        <div className="calendar-key"><span>● 실측</span><span>◆ 예측</span></div>
        <div className="segments" aria-label="달력 예측 단위">{Object.entries(periods).map(([key, value]) => <button key={key} aria-pressed={key === period} onClick={() => setPeriod(key)}>{value.label} 단위</button>)}</div>
      </div>
      <div className="month-grid" aria-label={month + ' 품목 가격'}>
        {weekdays.map(day => <div className="weekday" key={day}>{day}</div>)}
        {Array.from({ length: Math.ceil((monthStart.getUTCDay() + dayCount) / 7) * 7 }, (_, cell) => {
          const day = cell - monthStart.getUTCDay() + 1;
          if (day < 1 || day > dayCount) return <div className="day-cell outside" key={cell} />;
          const date = month + '-' + String(day).padStart(2, '0');
          const i = predictions.get(date);
          if (i !== undefined) {
            const entry = forecast[i];
            return <button className="day-cell prediction" key={date} aria-label={date + ' 예측 ' + won(entry.price)} aria-pressed={i === index} onClick={() => setIndex(i)}>
              <b>{day}</b><span>◆ <em>{won(entry.price)}</em></span></button>;
          }
          const actual = actualPrices.get(date);
          return <div className={`day-cell ${actual ? 'observed' : ''}`} key={date}><b>{day}</b>
            {actual && <span>● <em>{won(actual)}</em></span>}{date === asOf && <small>기준일</small>}</div>;
        })}
      </div>
    </section>
    <aside className="calendar-detail">
      <div className="date-detail"><small>선택한 예측일</small><h2>{fullDate.format(utcDate(point.date))}</h2>
        <div className="calendar-price"><span>{product.name} · {product.kg} kg</span><strong>{won(point.price)}</strong></div>
        <p>예측 범위　{won(point.low)} ~ {won(point.high)}</p>
        <button onClick={() => setIndex(forecast.findIndex(entry => entry.price === lowest))}>기간 내 최저가 보기 <span>→</span></button>
      </div>
      {children}
    </aside>
  </div>;
}
