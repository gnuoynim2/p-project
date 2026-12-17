package com.gallaemallae.backend.account;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.sql.Timestamp;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;

import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 회원가입·로그인과 사용자별 즐겨찾기·장바구니.
 * 비밀번호는 PBKDF2 해시로, 로그인 토큰은 SHA-256 해시로만 DB에 남긴다.
 * 테이블은 resources/db/accounts.sql에 있다.
 */
@Service
public class AccountService {

    static final Duration SESSION_LENGTH = Duration.ofDays(30);
    static final int MAX_LIST_SIZE = 200;
    static final int MAX_QTY = 999;

    private static final Pattern EMAIL = Pattern.compile("^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$");
    private static final Pattern ITEM_CODE = Pattern.compile("^[a-z0-9][a-z0-9-]{0,39}$");
    private static final SecureRandom RANDOM = new SecureRandom();
    private static final RowMapper<UserView> USER_ROW =
        (row, index) -> new UserView(row.getLong("id"), row.getString("name"), row.getString("email"));
    // 없는 이메일로 로그인해도 비밀번호 확인 시간이 같게 해서, 응답 시간으로 가입 여부를 알 수 없게 한다.
    private static final String DUMMY_HASH = PasswordHasher.hash("not-a-real-password");

    private final JdbcTemplate jdbc;

    public AccountService(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public record UserView(long id, String name, String email) {
    }

    public record AuthResponse(UserView user, String token) {
    }

    public record CartLine(String id, int qty) {
    }

    public record Lists(List<String> favorites, List<CartLine> cart) {
    }

    private record StoredUser(UserView user, String passwordHash) {
    }

    // ---- 회원 ----

    @Transactional
    public AuthResponse signUp(String name, String email, String password) {
        String cleanName = name == null ? "" : name.trim();
        String cleanEmail = normalizeEmail(email);
        if (cleanName.isEmpty()) {
            throw badRequest("이름을 입력해 주세요.");
        }
        if (cleanName.length() > 20) {
            throw badRequest("이름은 20자까지 쓸 수 있어요.");
        }
        checkEmail(cleanEmail);
        if (password == null || password.length() < 8) {
            throw badRequest("비밀번호는 8자 이상이어야 해요.");
        }
        if (password.length() > 128) {
            throw badRequest("비밀번호는 128자까지 쓸 수 있어요.");
        }
        if (!jdbc.query("SELECT id, name, email FROM app_user WHERE email = ?", USER_ROW, cleanEmail).isEmpty()) {
            throw emailTaken();
        }
        try {
            jdbc.update(
                "INSERT INTO app_user (email, name, password_hash) VALUES (?, ?, ?)",
                cleanEmail, cleanName, PasswordHasher.hash(password)
            );
        } catch (DuplicateKeyException sameMomentSignUp) {
            throw emailTaken();
        }
        UserView user = jdbc.query("SELECT id, name, email FROM app_user WHERE email = ?", USER_ROW, cleanEmail).get(0);
        return new AuthResponse(user, startSession(user.id()));
    }

    @Transactional
    public AuthResponse logIn(String email, String password) {
        String given = password == null ? "" : password;
        List<StoredUser> found = jdbc.query(
            "SELECT id, name, email, password_hash FROM app_user WHERE email = ?",
            (row, index) -> new StoredUser(USER_ROW.mapRow(row, index), row.getString("password_hash")),
            normalizeEmail(email)
        );
        if (found.isEmpty()) {
            PasswordHasher.matches(given, DUMMY_HASH); // 시간만 같게 쓰고 실패시킨다
            throw wrongCredentials();
        }
        if (!PasswordHasher.matches(given, found.get(0).passwordHash())) {
            throw wrongCredentials();
        }
        jdbc.update("DELETE FROM user_session WHERE expires_at < ?", now()); // 만료된 세션 정리
        UserView user = found.get(0).user();
        return new AuthResponse(user, startSession(user.id()));
    }

    public void logOut(String authorization) {
        String token = bearerToken(authorization);
        if (token != null) {
            jdbc.update("DELETE FROM user_session WHERE token_hash = ?", sha256(token));
        }
    }

    /** Authorization: Bearer 토큰의 주인. 없거나 만료됐으면 401. */
    public UserView requireUser(String authorization) {
        String token = bearerToken(authorization);
        if (token == null) {
            throw new AccountException(HttpStatus.UNAUTHORIZED, "로그인이 필요해요.");
        }
        String tokenHash = sha256(token);
        List<UserView> users = jdbc.query(
            """
            SELECT u.id, u.name, u.email
            FROM user_session s
            JOIN app_user u ON u.id = s.user_id
            WHERE s.token_hash = ? AND s.expires_at > ?
            """,
            USER_ROW, tokenHash, now()
        );
        if (users.isEmpty()) {
            throw new AccountException(HttpStatus.UNAUTHORIZED, "로그인이 만료됐어요. 다시 로그인해 주세요.");
        }
        // 쓰는 동안에는 로그인이 끊기지 않게, 남은 기간이 29일보다 짧아지면 다시 30일로 늘린다 (하루에 한 번쯤).
        Instant renewed = Instant.now().plus(SESSION_LENGTH);
        jdbc.update(
            "UPDATE user_session SET expires_at = ? WHERE token_hash = ? AND expires_at < ?",
            Timestamp.from(renewed), tokenHash, Timestamp.from(renewed.minus(Duration.ofDays(1)))
        );
        return users.get(0);
    }

    // ---- 즐겨찾기·장바구니 ----

    public Lists lists(long userId) {
        List<String> favorites = jdbc.query(
            "SELECT item_code FROM user_favorite WHERE user_id = ? ORDER BY sort_order",
            (row, index) -> row.getString("item_code"), userId
        );
        List<CartLine> cart = jdbc.query(
            "SELECT item_code, qty_kg FROM user_cart_item WHERE user_id = ? ORDER BY sort_order",
            (row, index) -> new CartLine(row.getString("item_code"), row.getInt("qty_kg")), userId
        );
        return new Lists(favorites, cart);
    }

    /** 즐겨찾기 전체를 받은 목록으로 바꾼다. 순서를 지키고 중복은 한 번만 남긴다. */
    @Transactional
    public Lists replaceFavorites(long userId, List<String> favorites) {
        if (favorites == null) {
            throw badRequest("favorites 목록이 없어요.");
        }
        checkSize(favorites.size());
        LinkedHashSet<String> unique = new LinkedHashSet<>();
        for (String code : favorites) {
            checkItemCode(code);
            unique.add(code);
        }
        jdbc.update("DELETE FROM user_favorite WHERE user_id = ?", userId);
        List<Object[]> rows = new ArrayList<>();
        for (String code : unique) {
            rows.add(new Object[] { userId, code, rows.size() });
        }
        if (!rows.isEmpty()) {
            jdbc.batchUpdate("INSERT INTO user_favorite (user_id, item_code, sort_order) VALUES (?, ?, ?)", rows);
        }
        return lists(userId);
    }

    /** 장바구니 전체를 받은 목록으로 바꾼다. 같은 품목이 두 번 오면 처음 것만 남긴다. */
    @Transactional
    public Lists replaceCart(long userId, List<CartLine> cart) {
        if (cart == null) {
            throw badRequest("cart 목록이 없어요.");
        }
        checkSize(cart.size());
        Map<String, Integer> unique = new LinkedHashMap<>();
        for (CartLine line : cart) {
            if (line == null) {
                throw badRequest("장바구니에 빈 줄이 있어요.");
            }
            checkItemCode(line.id());
            if (line.qty() < 1 || line.qty() > MAX_QTY) {
                throw badRequest("수량은 1kg에서 " + MAX_QTY + "kg까지예요.");
            }
            unique.putIfAbsent(line.id(), line.qty());
        }
        jdbc.update("DELETE FROM user_cart_item WHERE user_id = ?", userId);
        List<Object[]> rows = new ArrayList<>();
        for (Map.Entry<String, Integer> line : unique.entrySet()) {
            rows.add(new Object[] { userId, line.getKey(), line.getValue(), rows.size() });
        }
        if (!rows.isEmpty()) {
            jdbc.batchUpdate(
                "INSERT INTO user_cart_item (user_id, item_code, qty_kg, sort_order) VALUES (?, ?, ?, ?)", rows
            );
        }
        return lists(userId);
    }

    // ---- 도우미 ----

    private String startSession(long userId) {
        byte[] bytes = new byte[32];
        RANDOM.nextBytes(bytes);
        String token = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
        jdbc.update(
            "INSERT INTO user_session (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            sha256(token), userId, Timestamp.from(Instant.now().plus(SESSION_LENGTH))
        );
        return token;
    }

    static String bearerToken(String authorization) {
        if (authorization == null || !authorization.regionMatches(true, 0, "Bearer ", 0, 7)) {
            return null;
        }
        String token = authorization.substring(7).trim();
        return token.isEmpty() ? null : token;
    }

    static String sha256(String text) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    private static Timestamp now() {
        return Timestamp.from(Instant.now());
    }

    private static String normalizeEmail(String email) {
        return email == null ? "" : email.trim().toLowerCase(Locale.ROOT);
    }

    private static void checkEmail(String email) {
        if (email.isEmpty()) {
            throw badRequest("이메일을 입력해 주세요.");
        }
        if (email.length() > 254 || !EMAIL.matcher(email).matches()) {
            throw badRequest("이메일 형식이 맞지 않아요. 예: name@example.com");
        }
    }

    private static void checkItemCode(String code) {
        if (code == null || !ITEM_CODE.matcher(code).matches()) {
            throw badRequest("품목 코드가 올바르지 않아요. 영문 소문자, 숫자, -로 40자까지예요.");
        }
    }

    private static void checkSize(int size) {
        if (size > MAX_LIST_SIZE) {
            throw badRequest("한 번에 " + MAX_LIST_SIZE + "개까지 저장할 수 있어요.");
        }
    }

    private static AccountException badRequest(String message) {
        return new AccountException(HttpStatus.BAD_REQUEST, message);
    }

    private static AccountException wrongCredentials() {
        return new AccountException(HttpStatus.UNAUTHORIZED, "이메일이나 비밀번호가 맞지 않아요.");
    }

    private static AccountException emailTaken() {
        return new AccountException(HttpStatus.CONFLICT, "이미 가입한 이메일이에요. 로그인해 주세요.");
    }
}
