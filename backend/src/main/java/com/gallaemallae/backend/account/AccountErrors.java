package com.gallaemallae.backend.account;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/** 회원·목록 API의 오류 응답: 상태 코드 + {"message": "..."} */
@RestControllerAdvice(assignableTypes = { AccountController.class, MyListsController.class })
public class AccountErrors {

    public record ErrorBody(String message) {
    }

    @ExceptionHandler(AccountException.class)
    public ResponseEntity<ErrorBody> handle(AccountException error) {
        return ResponseEntity.status(error.status()).body(new ErrorBody(error.getMessage()));
    }
}
