import React, { useMemo, useState } from 'react';
import { won } from './marketData';
import { PERIOD_UNITS, axisName, dayName, int, spanName } from './forecastLabels';

// Drawing box in viewBox units. The SVG scales to the column width.
const W = 1000, H = 340, L = 58, R = 12, T = 44, B = 34;
const TAG_H = 26, TIP_W = 176, TIP_H = 72;

// Gridline spacing of 1, 2, 2.5, 3 or 5 times a power of ten, so labels stay round
// for both 1,000-won vegetables and 20,000-won beef.
function niceStep(raw) {
  const power = 10 ** Math.floor(Math.log10(raw));
  for (const m of [1, 2, 2.5, 3, 5]) if (m * power >= raw) return m * power;
  return 10 * power;
}

function layout(history, forecast) {
  const last = history.length - 1;
  const n = history.length + forecast.length;
  const values = history.map(point => point.price);
  forecast.forEach(point => values.push(point.low, point.high));
  const min = Math.min(...values);
  const max = Math.max(...values);
  const step = niceStep(Math.max((max - min) / 4, 10));
  const lo = Math.floor(min / step) * step;
  const hi = Math.max(lo + step, Math.ceil(max / step) * step);
  const x = i => L + (W - L - R) * i / (n - 1);
  const y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const pt = (i, v) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`;
  const ticks = [];
  for (let v = lo; v <= hi; v += step) ticks.push(v);
  const base = history[last].price;
  return {
    last, n, x, y, ticks,
    marks: [...new Set([0, Math.floor(last / 2), last, last + Math.ceil(forecast.length / 2), n - 1])],
    actual: 'M' + history.map((point, i) => pt(i, point.price)).join('L'),
    predicted: 'M' + pt(last, base) + 'L' + forecast.map((point, j) => pt(last + 1 + j, point.price)).join('L'),
    band: [
      pt(last, base),
      ...forecast.map((point, j) => pt(last + 1 + j, point.high)),
      ...forecast.map((point, j) => pt(last + 1 + j, point.low)).reverse(),
    ].join(' '),
  };
}

export default function ForecastChart({ period, history, forecast, selected, onSelect, ctx, name }) {
  const [hover, setHover] = useState(null);
  const g = useMemo(() => layout(history, forecast), [history, forecast]);
  const { last, n, x, y } = g;
  const unit = PERIOD_UNITS[period];

  const sel = forecast[selected];
  const selX = x(last + 1 + selected);
  const tagText = won(sel.price);
  const tagW = Math.round(20 + tagText.length * 8);
  const tagX = Math.max(L, Math.min(W - R - tagW, selX - tagW / 2));
  let tagY = y(sel.high) - 10 - TAG_H;
  if (tagY < T) tagY = y(sel.low) + 10;

  const hov = hover !== null && hover < n ? hover : null;
  let tip = null;
  if (hov !== null) {
    const future = hov > last;
    const point = future ? forecast[hov - last - 1] : history[hov];
    const hx = x(hov);
    tip = {
      x: hx,
      y: y(point.price),
      bx: hx + 14 + TIP_W > W - R ? hx - 14 - TIP_W : hx + 14,
      title: future
        ? `${spanName(period, point.date, ctx)} 예측`
        : hov === last ? `${ctx.live ? '오늘, ' : ''}${dayName(ctx.asOf)}` : spanName(period, point.date, ctx),
      price: won(point.price),
      note: future ? `범위 ${int(point.low)}~${won(point.high)}` : hov === last ? '기준 도매가' : '실제 가격',
    };
  }

  function indexAt(event) {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width) return null;
    const vx = (event.clientX - box.left) / box.width * W;
    return Math.max(0, Math.min(n - 1, Math.round((vx - L) / (W - L - R) * (n - 1))));
  }

  const futureLabel = `앞으로 ${forecast.length}${unit} 예측과 범위`;
  const futureFits = W - R - (x(last) + 12) >= futureLabel.length * 13;
  const axisText = i => i === last ? ctx.baseShort
    : i < last ? axisName(period, history[i].date) : axisName(period, forecast[i - last - 1].date);
  const label = `${name} 가격 그래프. ${ctx.baseWord} ${won(history[last].price)}, 선택한 예측 ${won(sel.price)}, `
    + `범위 ${int(sel.low)}~${won(sel.high)}.`;

  return (
    <svg className="fh-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label}
      onMouseMove={event => { const i = indexAt(event); if (i !== hov) setHover(i); }}
      onMouseLeave={() => setHover(null)}
      onClick={event => { const i = indexAt(event); if (i !== null && i > last) onSelect(i - last - 1); }}>
      <path className="fh-grid" d={g.ticks.map(v => `M${L} ${y(v).toFixed(1)}H${W - R}`).join(' ')} />
      {g.ticks.map(v => <text key={v} className="fh-tick" x={L - 10} y={y(v)}>{int(v)}</text>)}
      <polygon className="fh-band" points={g.band} />
      <line className="fh-today" x1={x(last)} x2={x(last)} y1={T} y2={H - B} />
      <path className="fh-actual" d={g.actual} />
      <path className="fh-predicted" d={g.predicted} />
      <text className="fh-zone" x={L} y={22}>최근 {history.length}{unit} 실제 가격</text>
      {/* A short forecast (one day on the map pages) leaves little room on the right: end the label at the edge. */}
      <text className="fh-zone fh-zone-future" x={futureFits ? x(last) + 12 : W - R} y={22}
        textAnchor={futureFits ? 'start' : 'end'}>{futureLabel}</text>
      <circle className="fh-dot-base" cx={x(last)} cy={y(history[last].price)} r={5} />
      <circle className="fh-dot" cx={selX} cy={y(sel.price)} r={6} />
      <rect className="fh-tag" x={tagX} y={tagY} width={tagW} height={TAG_H} rx={4} />
      <text className="fh-tag-text" x={tagX + tagW / 2} y={tagY + TAG_H / 2}>{tagText}</text>
      {g.marks.map(i => (
        <text key={i} className="fh-xlabel" x={x(i)} y={H - B + 22}
          textAnchor={i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle'}>{axisText(i)}</text>
      ))}
      {tip && (
        <g pointerEvents="none">
          <line className="fh-cross" x1={tip.x} x2={tip.x} y1={T} y2={H - B} />
          <circle className="fh-dot" cx={tip.x} cy={tip.y} r={5} />
          <rect className="fh-tip" x={tip.bx} y={T + 6} width={TIP_W} height={TIP_H} rx={6} />
          <text className="fh-tip-title" x={tip.bx + 12} y={T + 27}>{tip.title}</text>
          <text className="fh-tip-price" x={tip.bx + 12} y={T + 49}>{tip.price}</text>
          <text className="fh-tip-note" x={tip.bx + 12} y={T + 67}>{tip.note}</text>
        </g>
      )}
    </svg>
  );
}
