# 갈래말래 backend

Spring Boot 4.2, Java 17, PostgreSQL.

## 실행

1. PostgreSQL을 켜 둡니다. 팀 DB 그대로 씁니다.
2. 접속 정보를 환경 변수로 넣고 실행합니다. PowerShell에서는 이렇게 합니다 (`<>` 부분을 바꿔 넣기).
   ```powershell
   $env:SPRING_DATASOURCE_URL = "jdbc:postgresql://localhost:5432/<DB 이름>"
   $env:SPRING_DATASOURCE_USERNAME = "<DB 사용자>"
   $env:SPRING_DATASOURCE_PASSWORD = "<DB 비밀번호>"
   .\gradlew.bat bootRun
   ```
   macOS·Linux는 `export SPRING_DATASOURCE_URL=...` 뒤에 `./gradlew bootRun`. IntelliJ에서는 실행 구성의 Environment variables에 같은 세 줄을 넣습니다.
3. `http://localhost:8080`에서 열립니다. 켜질 때 `src/main/resources/db/accounts.sql`이 실행돼서 회원·목록 테이블이 없으면 만들고, 있으면 그대로 둡니다. 다른 테이블은 건드리지 않습니다.

켜질 때 `permission denied for schema public`이나 `must be owner of table` 오류가 나면, 접속한 DB 사용자에게 테이블을 만들 권한이 없는 것입니다. DB 소유자 계정으로 `accounts.sql`을 한 번 실행한 뒤, `application.properties`의 `spring.sql.init.mode`를 `never`로 바꿉니다.

## API

| 요청 | 내용 |
| --- | --- |
| `GET /api/items/{id}/prices` | 품목의 지난 가격 (`price_daily`) |
| `GET /api/items/{id}/forecast`, `GET /api/scorecard` | 예측, 성적표 (샘플) |
| `GET /api/datasets`, `GET /api/datasets/rows` | CSV 데이터 목록과 행 |
| `POST /api/auth/signup` | 회원가입. `{ name, email, password }` → 201 `{ user: { id, name, email }, token }` |
| `POST /api/auth/login` | 로그인. `{ email, password }` → 200, 위와 같은 모양 |
| `POST /api/auth/logout` | 로그아웃. 그 토큰만 끝냅니다 (다른 기기의 로그인은 그대로) → 204 |
| `GET /api/auth/me` | 지금 토큰의 사용자 → `{ user }` |
| `GET /api/me/lists` | 내 즐겨찾기·장바구니 → `{ favorites: ["cabbage"], cart: [{ id: "pork", qty: 5 }] }` |
| `PUT /api/me/favorites` | 즐겨찾기 전체를 바꿈. `{ favorites: [...] }` → 저장된 두 목록 |
| `PUT /api/me/cart` | 장바구니 전체를 바꿈. `{ cart: [{ id, qty }] }` → 저장된 두 목록 |

`/api/me/*`와 `/api/auth/me`, `/api/auth/logout`에는 `Authorization: Bearer <로그인 때 받은 token>`을 붙입니다.

오류는 `{ "message": "..." }`로 답하고, 이 문장을 화면에 그대로 보여 줘도 되게 썼습니다.

| 상태 | 언제 |
| --- | --- |
| 400 | 값이 잘못됨: 이름 1–20자, 이메일 형식, 비밀번호 8–128자, 품목 코드, 수량 |
| 401 | 토큰이 없거나 만료됨, 또는 이메일·비밀번호가 틀림 |
| 409 | 이미 가입한 이메일 |

## 회원과 사용자별 목록

코드는 `src/main/java/com/gallaemallae/backend/account/`, 테이블은 `src/main/resources/db/accounts.sql`에 있습니다.

| 테이블 | 내용 |
| --- | --- |
| `app_user` | 회원. 이메일은 소문자로 저장해서 대소문자가 달라도 같은 계정입니다 |
| `user_session` | 로그인 한 번에 한 줄. 토큰 자체가 아니라 토큰의 SHA-256만 저장합니다 |
| `user_favorite` | 즐겨찾기 (사용자, 품목 코드, 순서) |
| `user_cart_item` | 장바구니 (사용자, 품목 코드, 수량 kg 1–999, 순서) |

- 비밀번호는 PBKDF2-HMAC-SHA256(60만 번, 사용자마다 다른 솔트)으로 바꿔 `pbkdf2-sha256$반복$솔트$해시` 형태로만 저장합니다. JDK에 있는 기능이라 라이브러리를 더 받지 않습니다.
- 토큰은 로그인할 때마다 새로 만드는 무작위 값입니다. 30일 동안 쓰지 않으면 만료되고, 쓰는 동안에는 하루에 한 번 만료일이 30일 뒤로 늘어납니다.
- 품목 코드는 프론트엔드의 품목 id(`cabbage`, `pork` …)입니다. 영문 소문자·숫자·`-`로 40자까지, 한 목록에 200개까지 받습니다. 같은 품목이 두 번 오면 처음 것만 남깁니다.
- 팀 스키마(`V2__init_schema.sql`)의 `watchlist`·`menu`는 `item.id`(숫자)로 품목을 가리키는데, 화면의 품목 id는 아직 `item` 테이블과 연결되지 않아서 따로 저장합니다. 연결되면 그 표로 옮길 수 있습니다.
- 회원을 지우면(`DELETE FROM app_user WHERE id = ?`) 그 사람의 세션과 목록도 함께 지워집니다.
- 실제로 공개하기 전에 할 일: HTTPS로만 열기 (비밀번호와 토큰이 오가므로), 로그인 시도 횟수 제한 추가.

## 프론트엔드에서 부르기 (CORS)

브라우저는 다른 주소(예: `http://localhost:5173`)에서 연 화면이 이 서버를 부르는 것을 막기 때문에, 허용할 주소를 `application.properties`의 `app.cors.allowed-origins`에 적어 둡니다. 기본값은 Vite 개발 서버 주소 `http://localhost:5173,http://127.0.0.1:5173`입니다. 배포한 화면 주소를 더하려면 이 값을 바꾸거나 환경 변수 `APP_CORS_ALLOWED_ORIGINS`에 쉼표로 이어 넣습니다.

frontend-v2를 이 서버에 붙이는 방법은 `frontend-v2/README.md`의 **서버 연결**에 있습니다.

## 테스트

```powershell
.\gradlew.bat test
```

테스트도 위의 DB 환경 변수가 있어야 돌아갑니다. `AccountApiTests`는 `test-<무작위>@example.com` 계정을 만들어 가입 → 목록 저장 → 다른 기기 로그인 → 로그아웃을 확인하고, 끝나면 그 계정을 지웁니다.
