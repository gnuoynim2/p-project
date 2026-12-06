// The demo data starts from the viewer's own date, so it always reads as "today's" forecast.
function localDate() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}
export const asOf = localDate();
export const periods = {
  day: { label: '일', length: 7, step: 1, past: 14, summary: '향후 7일' },
  week: { label: '주', length: 4, step: 7, past: 8, summary: '향후 4주' },
  month: { label: '월', length: 3, past: 6, summary: '향후 3개월' },
};
export const products = [
  { id: 'cabbage', name: '배추', kg: 10, price: 26100, change: -3.1, trend: -.13 },
  { id: 'radish', name: '무', kg: 20, price: 22300, change: 2.4, trend: .09 },
  { id: 'onion', name: '양파', kg: 15, price: 19200, change: -1.8, trend: -.05 },
  { id: 'leek', name: '대파', kg: 1, price: 3150, change: 4.2, trend: .12 },
  { id: 'garlic', name: '마늘', kg: 1, price: 8200, change: .6, trend: .04 },
  { id: 'pepper', name: '청양고추', kg: 10, price: 58400, change: 6.8, trend: .11 },
  { id: 'potato', name: '감자', kg: 20, price: 32600, change: -4.6, trend: -.08 },
  { id: 'cucumber', name: '오이', kg: 10, price: 27800, change: 3.7, trend: .06 },
  { id: 'carrot', name: '당근', kg: 20, price: 35900, change: -2.1, trend: -.04 },
  { id: 'squash', name: '애호박', kg: 8, price: 21400, change: 0, trend: .02 },
  // Livestock and fishery demo items. Made-up values for checking the screen only.
  { id: 'pork', name: '돼지', kg: 1, price: 5240, change: 1.2, trend: .06 },
  { id: 'chicken', name: '닭', kg: 1, price: 2980, change: -.8, trend: -.03 },
  { id: 'beef', name: '소', kg: 1, price: 19600, change: .4, trend: .03 },
  { id: 'mackerel', name: '고등어', kg: 10, price: 48000, change: -2.6, trend: -.07 },
  { id: 'squid', name: '오징어', kg: 8, price: 112000, change: 3.3, trend: .1 },
  { id: 'flatfish', name: '광어', kg: 1, price: 17500, change: 1.9, trend: .05 },
];
const districts = [
  { name: '서울 송파구', lat: 37.5145, lng: 127.1059 },
  { name: '서울 강서구', lat: 37.55, lng: 126.8495 },
  { name: '경기 구리시', lat: 37.5943, lng: 127.1296 },
];
export { districts };
export const markets = [
  { id: 'garak', name: '가락시장', area: '서울 송파구', lat: 37.493, lng: 127.109, offers: { cabbage: 25200, radish: 21800, onion: 18700, leek: 3050, garlic: 8100 } },
  { id: 'gangseo', name: '강서시장', area: '서울 강서구', lat: 37.551, lng: 126.821, offers: { cabbage: 23900, radish: 21500, onion: 19000 } },
  { id: 'guri', name: '구리 농수산물시장', area: '경기 구리시', lat: 37.614, lng: 127.141, offers: { cabbage: 24600, radish: 22900, leek: 3100, garlic: 7900 } },
];
export const number = new Intl.NumberFormat('ko-KR').format;
export const won = value => `${number(Math.round(value))}원`;
export const percent = value => `${value > 0 ? '+' : ''}${value.toFixed(1)}%`;

function dateAt(offset, period) {
  const date = new Date(asOf + 'T00:00:00Z');
  if (period.step) date.setUTCDate(date.getUTCDate() + period.step * offset);
  else {
    // Clamp to the month's last day so Nov 30 + 3 months is Feb 28, not Mar 2.
    const day = date.getUTCDate();
    date.setUTCDate(1);
    date.setUTCMonth(date.getUTCMonth() + offset);
    const lastDay = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0)).getUTCDate();
    date.setUTCDate(Math.min(day, lastDay));
  }
  return date.toISOString().slice(0, 10);
}
export const shortDate = date => date.slice(5).replace('-', '.');
export function getSeries(product, key) {
  const period = periods[key];
  const { price, change, trend } = product;
  const history = Array.from({ length: period.past }, (_, index) => {
    const offset = index - period.past + 1;
    const movement = Math.sin(index * 1.72) * .022 + Math.cos(index * .68) * .037;
    const value = offset === 0 ? price : offset === -1 && key === 'day'
      ? price / (1 + change / 100)
      : price * (1 + movement + (offset / period.past) * (trend < 0 ? -.105 : .08));
    return { date: dateAt(offset, period), price: Math.round(value) };
  });
  const forecast = Array.from({ length: period.length }, (_, index) => {
    const progress = (index + 1) / period.length;
    const value = Math.round(price * (1 + trend * progress * (key === 'day' ? 1 : key === 'week' ? 1.23 : 1.48) + Math.sin(index * 1.3) * .014));
    const range = price * (.025 + .052 * progress);
    return { date: dateAt(index + 1, period), price: value, low: Math.round(value - range), high: Math.round(value + range) };
  });
  return { history, forecast };
}

function distance(origin, destination) {
  const radians = Math.PI / 180;
  const latitude = (destination.lat - origin.lat) * radians;
  const longitude = (destination.lng - origin.lng) * radians;
  const a = Math.sin(latitude / 2) ** 2 + Math.cos(origin.lat * radians) * Math.cos(destination.lat * radians) * Math.sin(longitude / 2) ** 2;
  return 6371 * 2 * Math.asin(Math.sqrt(a));
}

export function rankMarkets(markets, origin, selected, sort) {
  const rows = markets.map(market => {
    const available = selected.filter(product => market.offers[product.id]);
    const relativePrice = available.reduce((sum, product) => sum + market.offers[product.id] / product.price, 0) / (available.length || 1);
    const km = distance(origin, market);
    const score = 45 * Math.max(0, Math.min(1, (1.15 - relativePrice) / .30))
      + 30 * (1 / (1 + km / 10)) + 25 * available.length / selected.length;
    return { ...market, available, relativePrice, km, score };
  }).filter(market => market.available.length);
  return rows.sort((a, b) => {
    if (sort === 'distance') return a.km - b.km || b.score - a.score;
    if (sort === 'price') return a.relativePrice - b.relativePrice || b.score - a.score;
    if (sort === 'coverage') return b.available.length - a.available.length || b.score - a.score;
    return b.score - a.score;
  });
}

// Keep the supplier's pack sizes in the input. Convert measured and forecast
// prices together before any comparison or display rounding takes place.
export function perKilogram(product) {
  const series = Object.fromEntries(Object.entries(product.series).map(([key, values]) => [key, {
    history: values.history.map(point => ({ ...point, price: point.price / product.kg })),
    forecast: values.forecast.map(point => ({
      ...point,
      price: point.price / product.kg,
      low: point.low / product.kg,
      high: point.high / product.kg,
    })),
  }]));
  return { ...product, price: product.price / product.kg, kg: 1, series };
}
