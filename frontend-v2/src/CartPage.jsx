import React, { useEffect, useState } from 'react';
import { buildCategories } from './categories';
import { useSession } from './auth';
import { compare, dayName, int, labelContext } from './forecastLabels';
import { MinusIcon, PlusIcon } from './icons';
import { won } from './marketData';
import { MAX_QTY, addToCart, removeFromCart, setCartQty, useLists, useSyncState } from './userLists';

const DAY_MS = 86400000;
const time = iso => Date.parse(iso.slice(0, 10) + 'T00:00:00Z');

// The forecast closest to asOf + days. The weekly series goes first: its points match
// the backend's 7·14·21·28-day horizons. 한 달 뒤 is the 28-day (4주 뒤) forecast.
function pointNear(product, asOf, days, tolerance) {
  const target = time(asOf) + days * DAY_MS;
  let best = null;
  for (const key of ['week', 'day']) {
    for (const point of product.series?.[key]?.forecast ?? []) {
      const gap = Math.abs(time(point.date) - target) / DAY_MS;
      if (gap <= tolerance && (!best || gap < best.gap)) best = { point, gap };
    }
  }
  return best ? best.point : null;
}

const HORIZONS = [
  { id: 'now', title: '지금 사면', column: '지금', days: 0 },
  { id: 'week', title: '다음 주에 사면', column: '다음 주', when: '다음 주에', days: 7, tolerance: 2 },
  { id: 'month', title: '한 달 뒤에 사면', column: '한 달 뒤', when: '한 달 뒤에', days: 28, tolerance: 5 },
];

function verdict(totals, best) {
  const now = totals[0].amount;
  if (totals.every(total => total.amount === now)) return '언제 사도 금액이 같을 것 같아요.';
  if (best === 0) {
    const most = Math.max(...totals.slice(1).map(total => total.amount - now));
    return `지금 사는 게 가장 싸요. 기다리면 최대 ${won(most)} 더 들 것 같아요.`;
  }
  const save = now - totals[best].amount;
  return `${totals[best].when} 사면 지금보다 ${won(save)}(${(save / now * 100).toFixed(1)}%) 아낄 수 있을 것 같아요.`;
}

// Typed values are applied on Enter or when the field loses focus, so the field can be emptied while typing.
function QtyControl({ line }) {
  const [draft, setDraft] = useState(String(line.qty));
  useEffect(() => setDraft(String(line.qty)), [line.qty]);
  const apply = () => {
    const value = Number(draft);
    if (draft.trim() !== '' && Number.isFinite(value) && value >= 1) setCartQty(line.id, value);
    else setDraft(String(line.qty));
  };
  return (
    <div className="ap-qty" role="group" aria-label={`${line.name} 수량`}>
      <button type="button" aria-label={`${line.name} 1kg 줄이기`} disabled={line.qty <= 1}
        onClick={() => setCartQty(line.id, line.qty - 1)}><MinusIcon /></button>
      <input type="number" inputMode="numeric" min="1" max={MAX_QTY} step="1" value={draft}
        aria-label={`${line.name} 수량 (kg)`} onChange={event => setDraft(event.target.value)}
        onBlur={apply} onKeyDown={event => { if (event.key === 'Enter') apply(); }} />
      <span className="ap-qty-unit">kg</span>
      <button type="button" aria-label={`${line.name} 1kg 늘리기`} disabled={line.qty >= MAX_QTY}
        onClick={() => setCartQty(line.id, line.qty + 1)}><PlusIcon /></button>
    </div>
  );
}

function AddItem({ products, cart }) {
  const [choice, setChoice] = useState('');
  const inCart = new Set(cart.map(line => line.id));
  const groups = buildCategories([...products.values()])
    .map(category => ({ ...category, options: category.items.map(item => item.id).filter(id => !inCart.has(id)) }))
    .filter(category => category.options.length > 0);
  if (groups.length === 0) return <p className="ap-note">예측 화면의 품목을 모두 담았어요.</p>;
  const value = groups.some(group => group.options.includes(choice)) ? choice : groups[0].options[0];
  return (
    <form className="ap-add" onSubmit={event => { event.preventDefault(); addToCart(value, 1); }}>
      <label>
        품목 추가
        <select value={value} onChange={event => setChoice(event.target.value)}>
          {groups.map(group => (
            <optgroup key={group.id} label={group.name}>
              {group.options.map(id => <option key={id} value={id}>{products.get(id).name}</option>)}
            </optgroup>
          ))}
        </select>
      </label>
      <button type="submit" className="ap-primary"><PlusIcon />담기</button>
    </form>
  );
}

export default function CartPage({ dashboard, catalog }) {
  const { cart } = useLists();
  const current = useSession();
  const sync = useSyncState();
  const products = new Map(dashboard.products.map(product => [product.id, product]));
  const entries = new Map(catalog.map(entry => [entry.id, entry]));

  const lines = cart.map(line => {
    const product = products.get(line.id);
    const entry = entries.get(line.id);
    const prices = HORIZONS.map(horizon => {
      if (!product) return null;
      if (horizon.days === 0) return {
        price: product.price,
        low: product.price,
        high: product.price,
        date: product.actualDate
          ?? product.series?.day?.history?.at(-1)?.date
          ?? dashboard.asOf
      };
      return pointNear(product, dashboard.asOf, horizon.days, horizon.tolerance);
    });
    // An item the app no longer lists (축산·수산 put in the cart before they were dropped).
    const category = entry?.category ?? (product ? '' : '지금은 예측하지 않는 품목');
    return { ...line, name: product?.name ?? entry?.name ?? line.id, category, href: entry?.href ?? '#forecast', prices };
  });
  const counted = lines.filter(line => line.prices.every(Boolean));
  const totals = HORIZONS.map((horizon, i) => {
    const sum = key => counted.reduce((total, line) => total + Math.round(line.qty * line.prices[i][key]), 0);
    const dates = [...new Set(
      counted.map(line => line.prices[i].date)
    )].sort();

    return {
      ...horizon,
      amount: sum('price'),
      low: sum('low'),
      high: sum('high'),
      date: dates[0] ?? null,
      mixedDates: dates.length > 1
    };
  });
  const best = counted.length ? totals.reduce((min, total, i) => (total.amount < totals[min].amount ? i : min), 0) : -1;
  const kilograms = lines.reduce((total, line) => total + line.qty, 0);

  return (
    <section className="ap-page" aria-labelledby="ap-cart-title">
      <div>
        <h2 id="ap-cart-title" className="ap-title">장바구니</h2>
        <p className="ap-lead">
          {lines.length > 0
            ? `담은 품목 ${lines.length}개, 모두 ${kilograms}kg이에요. 지금 살 때와 다음 주, 한 달 뒤에 살 때의 금액을 비교해요.`
            : '사야 할 품목을 담으면 지금 살 때와 다음 주, 한 달 뒤에 살 때의 금액을 비교해 드려요.'}
        </p>
        {!current?.user && lines.length > 0 && (
          <p className="ap-note">지금은 이 브라우저에 저장돼요. <a href="#login?next=%23cart">로그인</a>하면 계정에 저장돼요.</p>
        )}
      </div>

      {lines.length === 0 && sync.status === 'loading' ? (
        <p className="ap-loading" role="status">계정에 저장한 장바구니를 불러오는 중이에요.</p>
      ) : lines.length === 0 ? (
        <div className="ap-empty">
          <p className="ap-empty-title">장바구니가 비어 있어요.</p>
          <p>아래에서 품목을 고르거나, 품목 화면의 장바구니에 담기 버튼을 눌러 주세요.</p>
          <AddItem products={products} cart={cart} />
        </div>
      ) : (
        <>
          {best >= 0 && <p className="ap-verdict" aria-live="polite">{verdict(totals, best)}</p>}
          {best >= 0 && (
            <div className="ap-totals">
              {totals.map((total, i) => {
                const diff = i > 0 ? compare(total.amount, totals[0].amount) : null;
                return (
                  <div key={total.id} className={i === best ? 'ap-total is-best' : 'ap-total'}>
                    <p className="ap-total-title">
                      {total.title}
                      {i === best && <span className="ap-best">{i === 0 ? '가장 싸요' : '예측상 가장 싸요'}</span>}
                    </p>
                    <p className="ap-total-when">
                      {total.mixedDates
                        ? (i === 0 ? '품목별 최신 도매가' : '품목별 인접 날짜 예측가')
                        : i === 0
                          ? `${labelContext(total.date).baseWord} 도매가`
                          : `${dayName(total.date)} 예측가`}
                    </p>
                    <p className="ap-total-amount"><span className="ap-mark">{won(total.amount)}</span></p>
                    {diff && (
                      <p className={`ap-total-diff fh-${diff.direction}`}>
                        {diff.direction === 'flat' ? '지금과 같아요' : `지금보다 ${diff.amount}`}
                      </p>
                    )}
                    {i > 0 && <p className="ap-total-range">범위 {int(total.low)}~{won(total.high)}</p>}
                  </div>
                );
              })}
            </div>
          )}

          <div className="ap-table-wrap">
            <table className="ap-table">
              <caption className="fh-sr-only">장바구니 품목과 사는 때별 금액</caption>
              <thead>
                <tr>
                  <th scope="col">품목</th>
                  <th scope="col">수량</th>
                  {HORIZONS.map(horizon => <th key={horizon.id} scope="col">{horizon.column}</th>)}
                  <th scope="col"><span className="fh-sr-only">빼기</span></th>
                </tr>
              </thead>
              <tbody>
                {lines.map(line => (
                  <tr key={line.id}>
                    <th scope="row">
                      <a className="ap-item-name" href={line.href}>{line.name}</a>
                      <span className="ap-cell-sub">{line.category}</span>
                    </th>
                    <td><QtyControl line={line} /></td>
                    {line.prices.map((point, i) => (
                      <td key={HORIZONS[i].id}>
                        {point ? (
                          <>
                            <span className="ap-cell-main">{won(line.qty * point.price)}</span>
                            <span className="ap-cell-sub">1kg {won(point.price)}</span>
                            <span className="ap-cell-sub">{dayName(point.date)}</span>
                          </>
                        ) : <span className="ap-cell-sub">예측 없음</span>}
                      </td>
                    ))}
                    <td>
                      <button type="button" className="ap-text-button" onClick={() => removeFromCart(line.id)}
                        aria-label={`${line.name} 빼기`}>빼기</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <AddItem products={products} cart={cart} />

          <div className="fh-notes">
            <p>금액은 1kg당 도매가에 수량을 곱한 값이에요. 다음 주는 7일 뒤, 한 달 뒤는 28일 뒤 예측가로 계산해요.</p>
            <p>실제 가격은 품목별 최신 조사 가격을 사용해요.</p>
            {totals.some(total => total.mixedDates) && (
              <p>품목별 가격 날짜가 달라 합계는 참고용으로 확인해 주세요.</p>
            )}
            <p>예측 금액은 참고용이에요. 실제 금액은 범위를 벗어날 수도 있어요.</p>
            {lines.length > counted.length && (
              <p>가격이나 예측이 없는 {lines.length - counted.length}개 품목은 합계에서 뺐어요.</p>
            )}
          </div>
        </>
      )}
    </section>
  );
}
