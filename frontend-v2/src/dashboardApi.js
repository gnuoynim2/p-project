import { asOf, getSeries, markets, periods, products } from './marketData';

function demoDashboard() {
  return {
    asOf,
    markets,
    news: products.map(product => ({
      id: 'brief-' + product.id,
      productIds: [product.id],
      title: product.name + ' 도매 시세, 전일 대비 ' + (product.change === 0 ? '보합' : Math.abs(product.change) + '% ' + (product.change > 0 ? '상승' : '하락')),
      summary: product.name + ' 1kg의 기준 도매가는 ' + Math.round(product.price / product.kg).toLocaleString('ko-KR') + '원입니다. 품목 상세에서 앞으로의 가격 범위를 확인할 수 있습니다.',
      source: '시세 브리핑',
      date: asOf,
    })),
    products: products.map(product => ({
      ...product,
      series: Object.fromEntries(Object.keys(periods).map(period => [period, getSeries(product, period)])),
    })),
  };
}

export function isDemoDashboard() {
  return !import.meta.env.VITE_DASHBOARD_URL;
}

export async function loadDashboard(signal) {
  if (isDemoDashboard()) return demoDashboard();

  const response = await fetch(import.meta.env.VITE_DASHBOARD_URL, { signal, headers: { Accept: 'application/json' } });
  if (!response.ok) throw new Error(`Dashboard HTTP ${response.status}`);
  const data = await response.json();
  const isPrice = price => Number.isFinite(price) && price > 0;
  const isPoint = point => typeof point?.date === 'string' && isPrice(point.price);
  const isSeries = series => Array.isArray(series?.history) && series.history.length >= 2 && series.history.every(isPoint)
    && Array.isArray(series.forecast) && series.forecast.length > 0
    && series.forecast.every(point => isPoint(point) && isPrice(point.low) && isPrice(point.high) && point.low <= point.price && point.price <= point.high);
  if (typeof data?.asOf !== 'string' || !Array.isArray(data.products) || data.products.length === 0
      || !data.products.every(product => typeof product?.id === 'string' && typeof product.name === 'string'
        && isPrice(product.price) && isPrice(product.kg) && Number.isFinite(product.change)
        && Object.keys(periods).every(key => isSeries(product.series?.[key])))
      || !Array.isArray(data.markets ?? []) || !(data.markets ?? []).every(market => typeof market?.id === 'string'
        && typeof market.name === 'string' && typeof market.area === 'string'
        && Number.isFinite(market.lat) && Number.isFinite(market.lng)
        && market.offers && typeof market.offers === 'object' && Object.values(market.offers).every(isPrice))) {
    throw new Error('Invalid dashboard response');
  }
  return { ...data, markets: data.markets ?? [] };
}
