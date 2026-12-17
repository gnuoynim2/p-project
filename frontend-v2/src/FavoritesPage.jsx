import React, { useEffect, useState } from 'react';
import { CartButton, FavoriteButton } from './ItemActions';
import { useSession } from './auth';
import { dailyChange } from './forecastLabels';
import { won } from './marketData';
import { useLists, useSyncState } from './userLists';

export default function FavoritesPage({ catalog }) {
  const { favorites } = useLists();
  const current = useSession();
  const sync = useSyncState();
  // Rows stay in place until the page is left, so a mistaken click on the star can be undone.
  const [shown, setShown] = useState(favorites);
  useEffect(() => {
    setShown(prev => {
      const added = favorites.filter(id => !prev.includes(id));
      return added.length ? [...prev, ...added] : prev;
    });
  }, [favorites]);
  const byId = new Map(catalog.map(entry => [entry.id, entry]));
  const rows = shown.map(id => byId.get(id)).filter(Boolean);

  return (
    <section className="ap-page" aria-labelledby="ap-favorites-title">
      <div>
        <h2 id="ap-favorites-title" className="ap-title">즐겨찾기</h2>
        <p className="ap-lead">자주 보는 품목을 모아 봐요. 품목 화면의 즐겨찾기 버튼으로 넣고 뺄 수 있어요.</p>
        {!current?.user && rows.length > 0 && (
          <p className="ap-note">지금은 이 브라우저에 저장돼요. <a href="#login?next=%23favorites">로그인</a>하면 계정에 저장돼요.</p>
        )}
      </div>

      {rows.length === 0 && sync.status === 'loading' ? (
        <p className="ap-loading" role="status">계정에 저장한 즐겨찾기를 불러오는 중이에요.</p>
      ) : rows.length === 0 ? (
        <div className="ap-empty">
          <p className="ap-empty-title">아직 즐겨찾기한 품목이 없어요.</p>
          <p>품목을 검색하거나 시세 지도에서 고른 뒤, 품목 화면의 즐겨찾기 버튼을 누르면 여기에 모여요.</p>
          <a className="ap-primary" href="#heatmap">시세 지도 보기</a>
        </div>
      ) : (
        <ul className="ap-list">
          {rows.map(entry => {
            const daily = dailyChange(entry.change);
            const kept = favorites.includes(entry.id);
            return (
              <li key={entry.id} className={kept ? 'ap-row' : 'ap-row is-removed'}>
                <div>
                  <a className="ap-row-name" href={entry.href}>{entry.name}</a>
                  <span className="ap-row-sub">{entry.category}{kept ? '' : ', 즐겨찾기에서 뺐어요'}</span>
                </div>
                <div>
                  <span className="ap-row-price">{entry.priceLabel} {won(entry.price)}</span>
                  <span className={`ap-row-sub fh-${daily.direction}`}>{entry.changeLabel} {daily.text}</span>
                </div>
                <div className="ap-row-actions">
                  {entry.cartable && <CartButton id={entry.id} name={entry.name} />}
                  <FavoriteButton id={entry.id} name={entry.name} />
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
