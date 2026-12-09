# 갈래말래 frontend-v2

시세 지도, 농축수산물 예측, 검색, 즐겨찾기, 장바구니, 로그인·회원가입이 있는 웹 화면입니다.

```sh
npm ci
npm run dev
```

`preview.html`은 설치 없이 브라우저로 바로 열어 보는 한 파일짜리 빌드입니다. `npm run build` 뒤에 다시 만들어야 최신 코드가 반영됩니다.

## 화면과 주소

| 주소 | 화면 |
| --- | --- |
| `#heatmap` (기본) | 시세 지도. 팀 검증 자료(`src/teamForecasts.json`)의 10개 품목 |
| `#heatmap/item/<id>` | 지도 품목의 검증 화면 |
| `#forecast`, `#forecast/item/<id>` | 농축수산물 예측 (농산·축산·수산, 일별·주별·월별) |
| `#favorites` | 즐겨찾기 목록 |
| `#cart` | 장바구니 |
| `#login`, `#signup` | 로그인, 회원가입. `?next=#cart`처럼 붙이면 끝난 뒤 그 화면으로 돌아갑니다. |

## 검색

머리말의 검색창에서 품목 이름, 다른 이름(돼지고기, 한우, 넙치 등), 초성(ㅂㅊ → 배추)으로 찾습니다. 다른 이름은 `src/catalog.js`의 `ALIASES`에 추가합니다. 예측 화면에 있는 품목은 예측 화면으로, 지도에만 있는 품목은 지도 품목 화면으로 엽니다.

## 즐겨찾기와 장바구니

- 품목 화면 제목 옆의 즐겨찾기, 장바구니에 담기 버튼으로 넣습니다. 장바구니는 예측 화면 품목만 담을 수 있습니다. 일주일·한 달 뒤 예측이 있어야 하기 때문입니다.
- 로그인하지 않아도 쓸 수 있고, 이 브라우저(localStorage)에 저장됩니다. 로그인하면 그때까지 담은 것이 계정으로 옮겨집니다.
- 저장 키는 `gallaemallae.lists.<user_key>`이고, user_key는 `guest:<브라우저 UUID>` 또는 `user:<계정 id>`입니다. DB의 `watchlist`(user_key, item_id)와 `menu`·`menu_ingredient`(장바구니를 메뉴 하나로)에 같은 키로 옮기면 됩니다. 서버에 저장하는 API는 아직 없습니다.

### 장바구니 금액

- 지금: 기준일 도매가 × 수량
- 다음 주: 7일 뒤 예측가 × 수량
- 한 달 뒤: 28일 뒤 예측가 × 수량

7일·28일은 DB `forecast.horizon_days`(7, 14, 28)와 같은 값입니다. 범위는 품목별 예측 범위의 하한·상한을 더한 값입니다.

## 로그인·회원가입

`VITE_API_URL`이 없으면 **예시 로그인**입니다. 계정이 이 브라우저에만 저장되고(비밀번호는 SHA-256 해시), 화면에도 그렇게 안내합니다. 보안 기능이 아니니 실제 서비스에는 쓰지 마세요.

`.env.local`에 `VITE_API_URL=http://localhost:8080`처럼 백엔드 주소를 넣으면 아래 API를 호출합니다. 백엔드에 이 API를 만들면 됩니다.

| 요청 | 본문 | 성공 응답 |
| --- | --- | --- |
| `POST /api/auth/signup` | `{ name, email, password }` | `{ user: { id, name, email }, token }` |
| `POST /api/auth/login` | `{ email, password }` | 위와 같음 |

이미 가입한 이메일은 409, 이메일·비밀번호가 틀리면 401로 응답하면 화면에 알맞은 안내가 나옵니다. 토큰은 localStorage의 `gallaemallae.session`에 저장됩니다.

## 파일

| 파일 | 내용 |
| --- | --- |
| src/MarketBoard.jsx | 진입점. 데이터 불러오기와 주소별 화면 고르기 |
| src/AppShell.jsx | 머리말(검색, 즐겨찾기, 장바구니, 계정)과 화면 탭 |
| src/MarketTiles.jsx | 시세 지도 |
| src/ForecastHome.jsx, ForecastChart.jsx | 예측 화면과 그래프 |
| src/SearchBox.jsx, catalog.js | 검색창, 검색할 품목 목록과 별칭 |
| src/FavoritesPage.jsx, CartPage.jsx, ItemActions.jsx | 즐겨찾기, 장바구니, 품목 화면의 두 버튼 |
| src/AuthPage.jsx, auth.js | 로그인·회원가입 화면과 계정 처리 |
| src/userLists.js, store.js | 즐겨찾기·장바구니 저장, 공통 저장소 |
| src/categories.js | 예측 화면의 분류와 품목 순서 |
| src/forecastHome.css, pages.css, tiles.css | 스타일 |
