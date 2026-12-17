import React, { useMemo, useState } from 'react';
import DragRow from './DragRow';
import ForecastChart from './ForecastChart';
import { CartButton, FavoriteButton } from './ItemActions';
import { buildCategories } from './categories';
import { won } from './marketData';
import { compare, dailyChange, dayName, int, labelContext, relativeName } from './forecastLabels';

const PERIODS = [
  { id: 'day', label: '일별' },
  { id: 'week', label: '주별' },
];

// One forecast screen: item tabs, the chosen item's forecast, chart and date strip.
// initialItemId opens a given item (map tiles and search results link to #forecast/item/<id>).
// missingName: the item someone asked for has no forecast yet; say so above the first item.
export default function ForecastHome({ dashboard, initialItemId, missingName = null }) {
  const categories = useMemo(() => buildCategories(dashboard.products), [dashboard]);
  const productCount = categories.reduce((sum, group) => sum + group.items.length, 0);
  const opening = categories.find(group => group.items.some(item => item.id === initialItemId));
  const [categoryId, setCategoryId] = useState(opening?.id ?? categories[0].id);
  const [picked, setPicked] = useState(opening ? { [opening.id]: initialItemId } : {}); // last item chosen per category
  const [period, setPeriod] = useState('day');
  const [index, setIndex] = useState(0);

  const category = categories.find(group => group.id === categoryId) ?? categories[0];
  const product = category.items.find(item => item.id === picked[category.id]) ?? category.items[0];
  const { history, forecast } = product.series[period] ?? product.series.day;

  const actualDate =
    product.actualDate ?? history.at(-1)?.date ?? dashboard.asOf;

  const forecastBaseDate =
    forecast[0]?.baseDate ?? actualDate;

  const ctx = labelContext(
    actualDate,
    undefined,
    forecastBaseDate
  );
  const selected = Math.min(index, forecast.length - 1);
  const point = forecast[selected];
  const answer = compare(point.price, product.price);
  const when = `${relativeName(period, point.date, ctx)}, ${dayName(point.date)}`;

  return (
    <div className="fh-detail">
      {missingName && (
        <div className="ap-banner" role="status">
          <p className="ap-banner-text">
            <strong>{missingName} 예측은 아직 준비 중이에요.</strong>
            {' '}{productCount > 8
              ? `지금은 ${productCount}개 품목의 예측을 볼 수 있어요.`
              : `지금은 ${categories.flatMap(group => group.items.map(item => item.name)).join(', ')} 예측을 볼 수 있어요.`}
          </p>
        </div>
      )}
      {categories.length > 1 && (
        <div className="fh-categories" role="group" aria-label="분류">
          {categories.map(group => (
            <button key={group.id} type="button" className="fh-category" aria-pressed={group.id === category.id}
              onClick={() => { setCategoryId(group.id); setIndex(0); }}>{group.name}</button>
          ))}
        </div>
      )}

      <DragRow className="fh-items" role="group" aria-label={`${category.name} 품목`} activeKey={product.id}>
        {category.items.map(item => {
          const daily = dailyChange(item.change);
          const itemCtx = labelContext(
            item.actualDate
              ?? item.series.day.history.at(-1)?.date
              ?? dashboard.asOf
          );
          return (
            <button key={item.id} type="button" className="fh-item" aria-pressed={item.id === product.id}
              onClick={() => { setPicked(prev => ({ ...prev, [category.id]: item.id })); setIndex(0); }}>
              <span className="fh-item-name"><span>{item.name}</span></span>
              <span className="fh-item-price">{itemCtx.baseWord} {won(item.price)}</span>
              <span className={`fh-item-change fh-${daily.direction}`}>전일 대비 {daily.text}</span>
            </button>
          );
        })}
      </DragRow>

      <section className="fh-forecast" aria-labelledby="fh-forecast-title">
        <div className="fh-forecast-top">
          <div className="fh-forecast-heading">
            <h2 id="fh-forecast-title" className="fh-forecast-title">{product.name} 1kg 도매가 예측</h2>
            <div className="ap-actions">
              <FavoriteButton id={product.id} name={product.name} />
              {product.series.week && <CartButton id={product.id} name={product.name} />}
            </div>
          </div>
          <div className="fh-periods" role="group" aria-label="예측 단위">
            {PERIODS.filter(option => product.series[option.id]).map(option => (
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
                <span className="fh-day-rel">{relativeName(period, day.date, ctx)}</span>
                <span className="fh-day-date">{dayName(day.date)}</span>
                <span className="fh-day-price">{won(day.price)}</span>
                <span className={`fh-day-change fh-${change.direction}`}>
                  {change.direction === 'flat' ? `${ctx.baseShort}과 같음` : `${ctx.baseShort}보다 ${change.percent}`}
                </span>
              </button>
            );
          })}
        </div>

        <ForecastReasons point={point} when={when} />
      </section>

      <div className="fh-notes">
        <p>실제 가격 기준일: {dayName(actualDate)}</p>
        <p>AI 예측 기준일: {dayName(forecastBaseDate)}</p>
        <p>가격은 도매가를 1kg으로 환산한 값이에요.</p>
        <p>주별 값도 평균이 아니라 그 날짜 하루의 가격이에요.</p>
        <p>예측 범위는 모델이 예상한 가격의 폭이고, 실제 가격은 이 범위를 벗어날 수 있어요.</p>
        {Number.isFinite(product.mape) && <p>최근 예측의 평균 오차는 {product.mape.toFixed(1)}%예요.</p>}
        {typeof dashboard.source === 'string' && dashboard.source !== '' && <p>도매가 출처: {dashboard.source}</p>}
      </div>
    </div>
  );
}

// 예측 이유(SHAP): 백엔드가 날짜마다 내려주는 상위 3개 요인.
// reasons 가 없으면(예측 이유가 아직 없는 날짜·데모 자료) 아무것도 그리지 않는다.
function ForecastReasons({ point, when }) {
  const reasons = Array.isArray(point.reasons) ? point.reasons : [];
  if (point.reasonNote !== 'flat' && reasons.length === 0) return null;
  const biggest = Math.max(1, ...reasons.map(reason => Math.abs(reason.contribution)));
  return (
    <div className="fh-why" aria-live="polite">
      <h3 className="fh-why-title">{when} 예측에 영향을 준 요인</h3>
      {point.reasonNote === 'flat' || reasons.length === 0
        ? <p className="fh-why-flat">큰 변화 요인 없이 보합으로 예상해요.</p>
        : (
          <ul className="fh-why-list">
            {reasons.map(reason => {
              const up = reason.contribution > 0;
              const size = Math.abs(reason.contribution);
              return (
                <li key={reason.factor} className="fh-why-row">
                  <span className={`fh-why-dir fh-${up ? 'up' : 'down'}`}>{up ? '▲ 올림' : '▼ 내림'}</span>
                  <span className="fh-why-text">{reason.text}</span>
                  <span className="fh-why-size">
                    <span className={`fh-why-bar fh-why-bar-${up ? 'up' : 'down'}`} style={{ width: `${Math.max(4, Math.round(80 * size / biggest))}px` }} aria-hidden="true" />
                    <span className="fh-why-num">{up ? '+' : '−'}{size.toFixed(1)}%p</span>
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      {point.reasonNote === 'mixed' && <p className="fh-why-note">오르는 요인과 내리는 요인이 맞서 거의 보합으로 예상해요.</p>}
      <p className="fh-why-foot">AI 모델이 이 예측을 계산할 때 크게 반영한 요인이에요. 실제 가격 변동의 원인을 확정하는 것은 아니에요.</p>
    </div>
  );
}
