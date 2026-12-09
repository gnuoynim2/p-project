import React from 'react';
import SearchBox from './SearchBox';
import { BasketIcon, StarIcon } from './icons';
import { logOut, useSession } from './auth';
import { dayName } from './forecastLabels';
import { useLists } from './userLists';

// Header (search, favorites, cart, account) and the screen tabs, around every page.
export default function AppShell({ route, hash, asOf, demo, catalog, children }) {
  const current = useSession();
  const { favorites, cart } = useLists();
  const onAuthPage = route.page === 'login' || route.page === 'signup';
  const back = onAuthPage ? route.next : hash;
  const authQuery = back ? '?next=' + encodeURIComponent(back) : '';
  const here = page => (route.page === page ? 'page' : undefined);

  return (
    <div className="fh-page">
      <header className="fh-header">
        <div className="ap-header-inner">
          <a className="ap-home" href="#heatmap">
            <span className="fh-logo" aria-hidden="true"><i /><i /><i /></span>
            <span className="fh-brand">갈래말래</span>
          </a>
          <h1 className="fh-service">농축수산물 시세 예측</h1>
          <SearchBox catalog={catalog} />
          <nav className="ap-tools" aria-label="내 메뉴">
            <a className="ap-link" href="#favorites" aria-current={here('favorites')}>
              <StarIcon filled={favorites.length > 0} />즐겨찾기
              {favorites.length > 0 && <span className="ap-count">{favorites.length}</span>}
            </a>
            <a className="ap-link" href="#cart" aria-current={here('cart')}>
              <BasketIcon />장바구니
              {cart.length > 0 && <span className="ap-count">{cart.length}</span>}
            </a>
            {current?.user ? (
              <>
                <span className="ap-user">{current.user.name}님</span>
                <button type="button" className="ap-text-button" onClick={logOut}>로그아웃</button>
              </>
            ) : (
              <>
                <a className="ap-link" href={'#login' + authQuery} aria-current={here('login')}>로그인</a>
                <a className="ap-outline" href={'#signup' + authQuery} aria-current={here('signup')}>회원가입</a>
              </>
            )}
          </nav>
        </div>
      </header>

      <main className="fh-main">
        <div className="ap-navrow">
          <nav className="market-nav" aria-label="화면 선택">
            <a href="#heatmap" aria-current={here('map')}>시세 지도</a>
            <a href="#forecast" aria-current={here('forecast')}>농축수산물 예측</a>
          </nav>
          {asOf && (
            <p className="fh-asof">
              {demo && <span className="fh-demo">예시 데이터</span>}
              <time dateTime={asOf}>{dayName(asOf)} 도매가 기준</time>
            </p>
          )}
        </div>
        {children}
      </main>
    </div>
  );
}
