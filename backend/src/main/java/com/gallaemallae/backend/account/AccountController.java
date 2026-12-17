package com.gallaemallae.backend.account;

import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

/**
 * 회원가입·로그인·로그아웃. 로그인하면 토큰을 주고, 이후 요청은 Authorization: Bearer 토큰으로 보낸다.
 */
@RestController
public class AccountController {

    private final AccountService accounts;

    public AccountController(AccountService accounts) {
        this.accounts = accounts;
    }

    public record SignUpRequest(String name, String email, String password) {
    }

    public record LogInRequest(String email, String password) {
    }

    public record MeResponse(AccountService.UserView user) {
    }

    @PostMapping("/api/auth/signup")
    @ResponseStatus(HttpStatus.CREATED)
    public AccountService.AuthResponse signUp(@RequestBody SignUpRequest request) {
        return accounts.signUp(request.name(), request.email(), request.password());
    }

    @PostMapping("/api/auth/login")
    public AccountService.AuthResponse logIn(@RequestBody LogInRequest request) {
        return accounts.logIn(request.email(), request.password());
    }

    @PostMapping("/api/auth/logout")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void logOut(@RequestHeader(value = "Authorization", required = false) String authorization) {
        accounts.logOut(authorization);
    }

    @GetMapping("/api/auth/me")
    public MeResponse me(@RequestHeader(value = "Authorization", required = false) String authorization) {
        return new MeResponse(accounts.requireUser(authorization));
    }
}
