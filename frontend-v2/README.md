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
- 백엔드에 연결하면(아래 **서버 연결**) 계정마다 서버에 저장되어, 다른 브라우저·다른 컴퓨터에서 로그인해도 같은 목록이 보입니다.

### 장바구니 금액

- 지금: 기준일 도매가 × 수량
- 다음 주: 7일 뒤 예측가 × 수량
- 한 달 뒤: 28일 뒤 예측가 × 수량

7일·28일은 DB `forecast.horizon_days`(7, 14, 28)와 같은 값입니다. 범위는 품목별 예측 범위의 하한·상한을 더한 값입니다.

## 로그인·회원가입

`VITE_API_URL`이 없으면 **예시 로그인**입니다. 계정과 목록이 이 브라우저에만 저장되고(비밀번호는 SHA-256 해시), 화면에도 그렇게 안내합니다. 보안 기능이 아니니 실제 서비스에는 쓰지 마세요. `preview.html`도 예시 로그인으로 만들어집니다.

## 서버 연결

팀 백엔드(`backend/`, Spring Boot)의 계정 API를 씁니다. 백엔드 실행 방법은 `backend/README.md`에 있습니다.

1. 백엔드를 켭니다 (기본 `http://localhost:8080`).
2. 이 폴더에 `.env.local` 파일을 만들고 한 줄을 넣습니다. 이 파일은 git에 올라가지 않습니다.
   ```
   VITE_API_URL=http://localhost:8080
   ```
3. `npm run dev`로 열고, 주소창의 주소(`http://localhost:5173`)로 들어갑니다. 백엔드는 이 주소에서 오는 요청만 받습니다. 다른 주소에서 열려면 백엔드의 `app.cors.allowed-origins`에 그 주소를 더합니다.

| 요청 | 본문 | 성공 응답 |
| --- | --- | --- |
| `POST /api/auth/signup` | `{ name, email, password }` | 201 `{ user: { id, name, email }, token }` |
| `POST /api/auth/login` | `{ email, password }` | 200, 위와 같음 |
| `POST /api/auth/logout` | 없음 | 204 |
| `GET /api/auth/me` | 없음 | `{ user }` |
| `GET /api/me/lists` | 없음 | `{ favorites: ["cabbage"], cart: [{ id: "pork", qty: 5 }] }` |
| `PUT /api/me/favorites` | `{ favorites: [...] }` (목록 전체) | 저장된 두 목록 |
| `PUT /api/me/cart` | `{ cart: [{ id, qty }] }` (목록 전체) | 저장된 두 목록 |

로그인 뒤의 요청에는 `Authorization: Bearer <token>`을 붙입니다. 토큰은 localStorage의 `gallaemallae.session`에 있습니다. 오류는 `{ message }`로 오고, 화면에 그 문장을 그대로 보여 줍니다 (409 이미 가입한 이메일, 401 로그인 필요·비밀번호 틀림, 400 잘못된 값).

화면이 하는 일 (`src/userLists.js`)

- 로그인할 때, 페이지를 열 때, 창으로 다시 돌아올 때 서버의 목록을 가져옵니다. 그 전까지는 이 브라우저에 남겨 둔 복사본을 보여 줍니다.
- 바꾸면 화면에 바로 보이고, 0.3초 뒤 그 목록 전체를 서버에 보냅니다. 같은 목록을 두 곳에서 바꾸면 나중에 저장한 쪽이 남습니다.
- 저장하지 못하면 화면 위에 알림과 **다시 시도** 버튼이 나옵니다. 바꾼 내용은 이 브라우저에 남아 있다가, 다시 시도하거나 인터넷이 다시 연결되거나 다음에 페이지를 열 때 서버로 갑니다.
- 로그아웃하면 남은 변경을 보낸 뒤 서버의 토큰을 지우고, 이 브라우저의 계정 복사본도 지웁니다. 서버가 토큰을 받지 않으면(30일 동안 안 쓴 로그인, DB를 지운 경우) 로그인이 만료됐다고 알려 줍니다.

## 파일

| 파일 | 내용 |
| --- | --- |
| src/MarketBoard.jsx | 진입점. 데이터 불러오기와 주소별 화면 고르기 |
| src/AppShell.jsx | 머리말(검색, 즐겨찾기, 장바구니, 계정)과 화면 탭 |
| src/MarketTiles.jsx | 시세 지도 |
| src/ForecastHome.jsx, ForecastChart.jsx | 예측 화면과 그래프 |
| src/SearchBox.jsx, catalog.js | 검색창, 검색할 품목 목록과 별칭 |
| src/FavoritesPage.jsx, CartPage.jsx, ItemActions.jsx | 즐겨찾기, 장바구니, 품목 화면의 두 버튼 |
| src/AuthPage.jsx, auth.js | 로그인·회원가입 화면, 계정 처리와 백엔드 요청 |
| src/userLists.js, store.js | 즐겨찾기·장바구니 저장과 서버 동기화, 공통 저장소 |
| src/categories.js | 예측 화면의 분류와 품목 순서 |
| src/forecastHome.css, pages.css, tiles.css | 스타일 |
