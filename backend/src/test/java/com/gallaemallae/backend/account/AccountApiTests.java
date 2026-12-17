package com.gallaemallae.backend.account;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.context.WebApplicationContext;

/**
 * 회원가입부터 다른 기기 로그인까지. 설정된 PostgreSQL에 테스트 계정을 만들고, 끝나면 지운다.
 */
@SpringBootTest
class AccountApiTests {

    private static final Pattern TOKEN = Pattern.compile("\"token\":\"([^\"]+)\"");

    @Autowired
    private WebApplicationContext context;

    @Autowired
    private JdbcTemplate jdbc;

    private MockMvc mvc;
    private String email;

    @BeforeEach
    void setUp() {
        mvc = MockMvcBuilders.webAppContextSetup(context).build();
        email = "test-" + UUID.randomUUID() + "@example.com";
    }

    @AfterEach
    void removeTestUser() {
        jdbc.update("DELETE FROM app_user WHERE email = ?", email); // 세션·목록도 함께 지워진다
    }

    @Test
    void listsFollowTheAccountToAnotherDevice() throws Exception {
        String token = signUp();

        mvc.perform(put("/api/me/favorites").header("Authorization", "Bearer " + token)
                .contentType(MediaType.APPLICATION_JSON)
                .content("{\"favorites\":[\"cabbage\",\"pork\",\"cabbage\"]}"))
            .andExpect(status().isOk());
        mvc.perform(put("/api/me/cart").header("Authorization", "Bearer " + token)
                .contentType(MediaType.APPLICATION_JSON)
                .content("{\"cart\":[{\"id\":\"pork\",\"qty\":5},{\"id\":\"squid\",\"qty\":1}]}"))
            .andExpect(status().isOk());

        // 다른 기기에서 로그인: 이메일 대소문자가 달라도 같은 계정
        String other = tokenFrom(mvc.perform(post("/api/auth/login")
                .contentType(MediaType.APPLICATION_JSON)
                .content("{\"email\":\"" + email.toUpperCase() + "\",\"password\":\"test1234\"}"))
            .andExpect(status().isOk())
            .andReturn().getResponse().getContentAsString());
        // Jackson 3은 필드 이름을 알파벳순으로 쓰므로 문자열 통째로 비교하지 않고 값만 본다.
        mvc.perform(get("/api/me/lists").header("Authorization", "Bearer " + other))
            .andExpect(status().isOk())
            .andExpect(jsonPath("$.favorites.length()").value(2)) // 중복은 한 번만, 순서는 그대로
            .andExpect(jsonPath("$.favorites[0]").value("cabbage"))
            .andExpect(jsonPath("$.favorites[1]").value("pork"))
            .andExpect(jsonPath("$.cart.length()").value(2))
            .andExpect(jsonPath("$.cart[0].id").value("pork"))
            .andExpect(jsonPath("$.cart[0].qty").value(5))
            .andExpect(jsonPath("$.cart[1].id").value("squid"))
            .andExpect(jsonPath("$.cart[1].qty").value(1));

        mvc.perform(post("/api/auth/logout").header("Authorization", "Bearer " + other))
            .andExpect(status().isNoContent());
        mvc.perform(get("/api/me/lists").header("Authorization", "Bearer " + other))
            .andExpect(status().isUnauthorized());
        mvc.perform(get("/api/me/lists").header("Authorization", "Bearer " + token))
            .andExpect(status().isOk()); // 첫 기기는 그대로 로그인돼 있다
    }

    @Test
    void refusesDuplicatesWrongPasswordsAndBadInput() throws Exception {
        String token = signUp();
        mvc.perform(post("/api/auth/signup").contentType(MediaType.APPLICATION_JSON)
                .content("{\"name\":\"다시\",\"email\":\"" + email + "\",\"password\":\"test1234\"}"))
            .andExpect(status().isConflict());
        mvc.perform(post("/api/auth/login").contentType(MediaType.APPLICATION_JSON)
                .content("{\"email\":\"" + email + "\",\"password\":\"wrong-password\"}"))
            .andExpect(status().isUnauthorized());
        mvc.perform(get("/api/me/lists"))
            .andExpect(status().isUnauthorized());
        mvc.perform(put("/api/me/cart").header("Authorization", "Bearer " + token)
                .contentType(MediaType.APPLICATION_JSON)
                .content("{\"cart\":[{\"id\":\"pork\",\"qty\":0}]}"))
            .andExpect(status().isBadRequest());
        mvc.perform(put("/api/me/favorites").header("Authorization", "Bearer " + token)
                .contentType(MediaType.APPLICATION_JSON)
                .content("{\"favorites\":[\"Not A Code!\"]}"))
            .andExpect(status().isBadRequest());
    }

    @Test
    void storesOnlyHashes() throws Exception {
        String token = signUp();
        String stored = jdbc.queryForObject("SELECT password_hash FROM app_user WHERE email = ?", String.class, email);
        assertTrue(stored.startsWith("pbkdf2-sha256$"));
        Integer sessions = jdbc.queryForObject(
            "SELECT COUNT(*) FROM user_session WHERE token_hash = ?", Integer.class, AccountService.sha256(token));
        assertEquals(1, sessions);
    }

    private String signUp() throws Exception {
        return tokenFrom(mvc.perform(post("/api/auth/signup")
                .contentType(MediaType.APPLICATION_JSON)
                .content("{\"name\":\"테스트\",\"email\":\"" + email + "\",\"password\":\"test1234\"}"))
            .andExpect(status().isCreated())
            .andReturn().getResponse().getContentAsString());
    }

    private static String tokenFrom(String body) {
        Matcher matcher = TOKEN.matcher(body);
        assertTrue(matcher.find(), "응답에 token이 없어요: " + body);
        return matcher.group(1);
    }
}
