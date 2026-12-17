import React from 'react';
import { CheckIcon, PlusIcon, StarIcon } from './icons';
import { addToCart, toggleFavorite, useLists } from './userLists';

export function FavoriteButton({ id, name }) {
  const { favorites } = useLists();
  const on = favorites.includes(id);
  return (
    <button type="button" className="ap-chip" aria-pressed={on} aria-label={`${name} 즐겨찾기`} onClick={() => toggleFavorite(id)}>
      <StarIcon filled={on} />즐겨찾기
    </button>
  );
}

// One button in both states, so keyboard focus stays put after adding.
export function CartButton({ id, name }) {
  const { cart } = useLists();
  const line = cart.find(item => item.id === id);
  if (line) {
    return (
      <button type="button" className="ap-chip ap-chip-done" onClick={() => { location.hash = '#cart'; }}
        aria-label={`장바구니에 ${name} ${line.qty}kg이 있어요. 장바구니 보기`}>
        <CheckIcon />장바구니에 있어요<span className="ap-chip-note">{line.qty}kg</span>
      </button>
    );
  }
  return (
    <button type="button" className="ap-chip" onClick={() => addToCart(id, 1)} aria-label={`${name} 장바구니에 담기`}>
      <PlusIcon />장바구니에 담기
    </button>
  );
}
