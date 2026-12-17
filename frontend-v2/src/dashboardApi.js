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
  const isProduct = product => typeof product?.id === 'string' && typeof product.name === 'string'
    && (product.category === undefined || product.category === null || typeof product.category === 'string')
    && isPrice(product.price) && isPrice(product.kg) && Number.isFinite(product.change)
    && Object.keys(periods).every(key => isSeries(product.series?.[key]));
  const isMarket = market => typeof market?.id === 'string'
    && typeof market.name === 'string' && typeof market.area === 'string'
    && Number.isFinite(market.lat) && Number.isFinite(market.lng)
    && market.offers && typeof market.offers === 'object' && Object.values(market.offers).every(isPrice);
  if (typeof data?.asOf !== 'string' || !Array.isArray(data.products) || !Array.isArray(data.markets ?? [])) {
    throw new Error('Invalid dashboard response');
  }
  // 품목이 많아도 하나가 잘못됐다고 화면 전체를 막지 않는다: 형식이 맞는 품목만 쓰고, 뺀 품목은 콘솔에 남긴다.
  const products = data.products.filter(isProduct);
  const dropped = data.products.length - products.length;
  if (dropped > 0) {
    console.warn(`[dashboard] 형식이 맞지 않아 뺀 품목 ${dropped}개:`,
      data.products.filter(product => !isProduct(product)).map(product => product?.id ?? product?.name).slice(0, 20));
  }
  if (products.length === 0) throw new Error('Invalid dashboard response');
  const markets = (data.markets ?? []).filter(isMarket);
  return { ...data, products, markets };
}
