package com.gallaemallae.backend.account;

import org.springframework.http.HttpStatus;

/** 사용자에게 그대로 보여 줄 수 있는 오류. AccountErrors가 {"message": ...}로 바꿔 응답한다. */
public class AccountException extends RuntimeException {

    private final HttpStatus status;

    public AccountException(HttpStatus status, String message) {
        super(message);
        this.status = status;
    }

    public HttpStatus status() {
        return status;
    }
}
