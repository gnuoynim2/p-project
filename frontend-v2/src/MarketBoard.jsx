import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { instruments, validationDashboard } from './MarketTiles';
import ForecastHome from './ForecastHome';
import { loadDashboard } from './dashboardApi';
import { perKilogram } from './marketData';
import './forecastHome.css';

function BoardRoot() {
  const [dashboard, setDashboard] = useState(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    loadDashboard(controller.signal)
      .then(data => setDashboard({ ...data, products: data.products.map(perKilogram) }))
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [attempt]);

  const [route,setRoute] = useState(location.hash);
  useEffect(()=>{
    const navigate = ()=>{setRoute(location.hash);window.scrollTo(0,0);};
    window.addEventListener('hashchange',navigate);
    return ()=>window.removeEventListener('hashchange',navigate);
  },[]);
  const item = instruments.find(p=>route==='#heatmap/item/'+p.id);
  if (item) return <ForecastHome key={item.id} dashboard={validationDashboard(item)}/>;
  if (dashboard || route !== '#forecast') return <ForecastHome key={route} dashboard={dashboard} map={route !== '#forecast'} />;
  return (
    <main className="fh-status" role="status">
      <h1>갈래말래</h1>
      <p>{error ? '도매 시세를 불러오지 못했어요. 인터넷 연결을 확인한 뒤 다시 시도해 주세요.' : '도매 시세를 불러오는 중이에요.'}</p>
      {error && (
        <button type="button" className="fh-retry" onClick={() => { setError(false); setAttempt(n => n + 1); }}>다시 시도</button>
      )}
    </main>
  );
}

createRoot(document.getElementById('root')).render(<BoardRoot />);
