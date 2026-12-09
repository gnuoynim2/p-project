package com.gallaemallae.backend.account;

import java.util.List;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

/**
 * 로그인한 사용자의 즐겨찾기·장바구니. PUT은 목록 전체를 바꾸고, 저장된 두 목록을 돌려준다.
 */
@RestController
public class MyListsController {

    private final AccountService accounts;

    public MyListsController(AccountService accounts) {
        this.accounts = accounts;
    }

    public record FavoritesRequest(List<String> favorites) {
    }

    public record CartRequest(List<AccountService.CartLine> cart) {
    }

    @GetMapping("/api/me/lists")
    public AccountService.Lists lists(@RequestHeader(value = "Authorization", required = false) String authorization) {
        return accounts.lists(accounts.requireUser(authorization).id());
    }

    @PutMapping("/api/me/favorites")
    public AccountService.Lists replaceFavorites(
        @RequestHeader(value = "Authorization", required = false) String authorization,
        @RequestBody FavoritesRequest request
    ) {
        return accounts.replaceFavorites(accounts.requireUser(authorization).id(), request.favorites());
    }

    @PutMapping("/api/me/cart")
    public AccountService.Lists replaceCart(
        @RequestHeader(value = "Authorization", required = false) String authorization,
        @RequestBody CartRequest request
    ) {
        return accounts.replaceCart(accounts.requireUser(authorization).id(), request.cart());
    }
}
