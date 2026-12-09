import React, { useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import AppShell from './AppShell';
import AuthPage from './AuthPage';
import CartPage from './CartPage';
import FavoritesPage from './FavoritesPage';
import ForecastHome from './ForecastHome';
import MarketTiles, { instruments, validationDashboard } from './MarketTiles';
import { buildCatalog } from './catalog';
import { isDemoDashboard, loadDashboard } from './dashboardApi';
import { perKilogram } from './marketData';
import { useLists } from './userLists';
import './forecastHome.css';
import './pages.css';

// #heatmap                  시세 지도 (기본)
// #heatmap/item/<id>        지도 품목의 검증 화면
// #forecast[/item/<id>]     농축수산물 예측
// #favorites, #cart         즐겨찾기, 장바구니
// #login, #signup[?next=]   로그인, 회원가입 (끝나면 next 화면으로)
export function parseRoute(hash) {
  const [path, query = ''] = hash.replace(/^#/, '').split('?');
  const parts = path.split('/');
  if (parts[0] === 'heatmap' && parts[1] === 'item' && parts[2]) return { page: 'instrument', id: parts[2] };
  if (parts[0] === 'forecast') return { page: 'forecast', id: parts[1] === 'item' ? parts[2] : undefined };
  if (['favorites', 'cart', 'login', 'signup'].includes(parts[0])) {
    return { page: parts[0], next: new URLSearchParams(query).get('next') ?? '' };
  }
  return { page: 'map' };
}

const TITLES = { map: '시세 지도', forecast: '농축수산물 예측', favorites: '즐겨찾기', cart: '장바구니', login: '로그인', signup: '회원가입' };

function NotFound() {
  return (
    <div className="ap-empty">
      <p className="ap-empty-title">그 품목을 찾지 못했어요.</p>
      <p>주소가 바뀌었거나 아직 예측이 없는 품목이에요. 시세 지도에서 다시 골라 주세요.</p>
      <a className="ap-primary" href="#heatmap">시세 지도 보기</a>
    </div>
  );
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
      .then(data => setDashboard({ ...data, products: data.products.map(perKilogram) }))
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
  const instrument = route.page === 'instrument' ? instruments.find(item => item.id === route.id) : null;

  useEffect(() => {
    document.title = `${instrument?.name ?? TITLES[route.page] ?? '품목'} | 갈래말래`;
  }, [hash, instrument, route.page]);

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
  if (route.page === 'instrument') {
    if (instrument) {
      const validation = validationDashboard(instrument);
      body = <ForecastHome key={hash} dashboard={validation} />;
      asOf = validation.asOf;
    } else {
      body = <NotFound />;
    }
  } else if (route.page === 'forecast' || route.page === 'cart') {
    if (dashboard) {
      asOf = dashboard.asOf;
      demo = isDemoDashboard();
      body = route.page === 'forecast'
        ? <ForecastHome key={hash} dashboard={dashboard} initialItemId={route.id} cartable />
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
    body = <MarketTiles />;
    asOf = instruments[0].last.date;
  }

  return <AppShell route={route} hash={hash} asOf={asOf} demo={demo} catalog={catalog}>{body}</AppShell>;
}

createRoot(document.getElementById('root')).render(<BoardRoot />);
