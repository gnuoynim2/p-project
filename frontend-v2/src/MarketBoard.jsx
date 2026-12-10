import React, { useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import AppShell from './AppShell';
import AuthPage from './AuthPage';
import CartPage from './CartPage';
import FavoritesPage from './FavoritesPage';
import ForecastHome from './ForecastHome';
import MarketTiles, { instruments } from './MarketTiles';
import { buildCatalog } from './catalog';
import { ITEM_IDS } from './categories';
import { isDemoDashboard, loadDashboard } from './dashboardApi';
import { perKilogram } from './marketData';
import { useLists } from './userLists';
import './forecastHome.css';
import './pages.css';

// #heatmap                  시세 지도 (기본). 타일을 누르면 그 품목의 예측 화면으로 간다.
// #forecast[/item/<id>]     농산물 예측
// #favorites, #cart         즐겨찾기, 장바구니
// #login, #signup[?next=]   로그인, 회원가입 (끝나면 next 화면으로)
// 예전 지도 품목 주소(#heatmap/item/<id>)도 예측 화면으로 연다.
export function parseRoute(hash) {
  const [path, query = ''] = hash.replace(/^#/, '').split('?');
  const parts = path.split('/');
  if ((parts[0] === 'forecast' || parts[0] === 'heatmap') && parts[1] === 'item' && parts[2]) return { page: 'forecast', id: parts[2] };
  if (parts[0] === 'forecast') return { page: 'forecast' };
  if (['favorites', 'cart', 'login', 'signup'].includes(parts[0])) {
    return { page: parts[0], next: new URLSearchParams(query).get('next') ?? '' };
  }
  return { page: 'map' };
}

const TITLES = { map: '시세 지도', forecast: '농산물 예측', favorites: '즐겨찾기', cart: '장바구니', login: '로그인', signup: '회원가입' };

// Only the items in categories.js. If a backend sends none of them, keep what it sent so the
// screen still shows something (ForecastHome then lists its first three products).
function onlyListedItems(products) {
  const listed = products.filter(product => ITEM_IDS.has(product.id));
  return listed.length > 0 ? listed : products;
}

function BoardRoot() {
  const [dashboard, setDashboard] = useState(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [hash, setHash] = useState(location.hash);
  const { owner } = useLists();

  useEffect(() => {
    const controller = new AbortController();
    loadDashboard(controller.signal)
      .then(data => setDashboard({ ...data, products: onlyListedItems(data.products).map(perKilogram) }))
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [attempt]);

  useEffect(() => {
    const navigate = () => { setHash(location.hash); window.scrollTo(0, 0); };
    window.addEventListener('hashchange', navigate);
    return () => window.removeEventListener('hashchange', navigate);
  }, []);

  const route = parseRoute(hash);
  const catalog = useMemo(() => buildCatalog(dashboard), [dashboard]);
  const forecastIds = useMemo(() => (dashboard ? new Set(dashboard.products.map(product => product.id)) : null), [dashboard]);
  // An item someone asked for (a map tile, a search result) that has no forecast yet.
  const missing = route.page === 'forecast' && route.id && forecastIds && !forecastIds.has(route.id)
    ? catalog.find(entry => entry.id === route.id)?.name ?? null
    : null;

  useEffect(() => {
    document.title = `${TITLES[route.page] ?? '품목'} | 갈래말래`;
  }, [hash, route.page]);

  const waiting = (
    <div className="fh-status" role="status">
      <p>{error ? '도매 시세를 불러오지 못했어요. 인터넷 연결을 확인한 뒤 다시 시도해 주세요.' : '도매 시세를 불러오는 중이에요.'}</p>
      {error && (
        <button type="button" className="fh-retry" onClick={() => { setError(false); setAttempt(n => n + 1); }}>다시 시도</button>
      )}
    </div>
  );

  let body;
  let asOf;
  let demo = false;
  if (route.page === 'forecast' || route.page === 'cart') {
    if (dashboard) {
      asOf = dashboard.asOf;
      demo = isDemoDashboard();
      body = route.page === 'forecast'
        ? <ForecastHome key={hash} dashboard={dashboard} initialItemId={route.id} missingName={missing} />
        : <CartPage dashboard={dashboard} catalog={catalog} />;
    } else {
      body = waiting;
    }
  } else if (route.page === 'favorites') {
    body = dashboard || error ? <FavoritesPage key={owner} catalog={catalog} /> : waiting;
    if (dashboard) {
      asOf = dashboard.asOf;
      demo = isDemoDashboard();
    }
  } else if (route.page === 'login' || route.page === 'signup') {
    body = <AuthPage key={route.page} mode={route.page} next={route.next} />;
  } else {
    body = <MarketTiles forecastIds={forecastIds} />;
    asOf = instruments[0].last.date;
  }

  return <AppShell route={route} hash={hash} asOf={asOf} demo={demo} catalog={catalog}>{body}</AppShell>;
}

createRoot(document.getElementById('root')).render(<BoardRoot />);
