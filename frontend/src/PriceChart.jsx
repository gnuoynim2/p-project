import React, { useLayoutEffect, useRef } from 'react';
import { number, shortDate, won } from './marketData';

function draw(canvas, width, history, forecast, selected) {
  const height = 265;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const c = canvas.getContext('2d');
  c.scale(ratio, ratio);
  const style = getComputedStyle(canvas);
  const color = name => style.getPropertyValue(name).trim();
  const left = 53, right = width - 15, top = 29, bottom = height - 32;
  const values = [...history.map(point => point.price), ...forecast.flatMap(point => [point.low, point.high])];
  const min = Math.min(...values), max = Math.max(...values);
  const tick = Math.max(100, Math.ceil((max - min) / 4 / 100) * 100);
  const low = Math.floor(min / tick) * tick;
  const high = Math.max(low + tick, Math.ceil(max / tick) * tick);
  const points = [...history, ...forecast];
  const x = index => left + (right - left) * index / (points.length - 1);
  const y = value => bottom - (value - low) / (high - low) * (bottom - top);
  const last = history.length - 1;
  c.fillStyle = color('--wash');
  c.fillRect(x(last), top, right - x(last), bottom - top);
  c.font = '11px system-ui';
  c.textBaseline = 'middle';
  for (let value = low; value <= high; value += tick) {
    c.strokeStyle = color('--line');
    c.beginPath();
    c.moveTo(left, y(value));
    c.lineTo(right, y(value));
    c.stroke();
    c.fillStyle = color('--muted');
    c.textAlign = 'right';
    c.fillText(number(value), left - 8, y(value));
  }
  c.fillStyle = color('--muted');
  const dates = width < 480 ? [0, last, points.length - 1] : [0, Math.floor(last / 2), last, last + Math.ceil(forecast.length / 2), points.length - 1];
  for (const index of new Set(dates)) {
    c.textAlign = index === points.length - 1 ? 'right' : 'center';
    c.fillText(index === last ? '오늘' : shortDate(points[index].date), x(index), bottom + 17);
  }
  c.textAlign = 'left';
  c.fillText('원/kg', left - 15, 13);
  c.fillStyle = color('--accent');
  c.fillText('예측 구간', x(last) + 8, 13);

  c.beginPath();
  c.moveTo(x(last), y(history[last].price));
  forecast.forEach((point, i) => c.lineTo(x(last + i + 1), y(point.high)));
  forecast.slice().reverse().forEach((point, i) => c.lineTo(x(points.length - 1 - i), y(point.low)));
  c.closePath();
  c.fillStyle = color('--band');
  c.fill();

  function line(series, start, stroke, dash) {
    c.beginPath();
    c.strokeStyle = stroke;
    c.lineWidth = 2.3;
    c.lineJoin = 'round';
    c.setLineDash(dash);
    series.forEach((point, index) => c.lineTo(x(start + index), y(point.price)));
    c.stroke();
    c.setLineDash([]);
  }

  line(history, 0, color('--actual'), []);
  line([history[last], ...forecast], last, color('--accent'), [6, 5]);

  function dot(index, stroke) {
    c.beginPath();
    c.arc(x(index), y(points[index].price), 4.5, 0, Math.PI * 2);
    c.fillStyle = color('--panel');
    c.fill();
    c.strokeStyle = stroke;
    c.stroke();
  }
  dot(last, color('--actual'));
  dot(last + selected + 1, color('--accent'));
}

export default function PriceChart({ history, forecast, selected, theme, product }) {
  const canvas = useRef(null);
  useLayoutEffect(() => {
    const element = canvas.current;
    const render = () => draw(element, element.clientWidth, history, forecast, selected);
    render();
    const observer = new ResizeObserver(render);
    observer.observe(element);
    return () => observer.disconnect();
  }, [history, forecast, selected, theme]);
  const point = forecast[selected];
  return <canvas ref={canvas} role="img" aria-label={`${product.name} 도매 시세. 오늘 ${won(product.price)}, ${shortDate(point.date)} 예측 ${won(point.price)}, 범위 ${won(point.low)}에서 ${won(point.high)}.`} />;
}
