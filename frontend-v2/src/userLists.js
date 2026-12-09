import { createStore, randomId, readJSON, removeKey, useStore, writeJSON } from './store';
import { session, startedHere } from './auth';

// Favorites and the cart belong to one owner: a logged-in account ("user:<id>")
// or this browser ("guest:<uuid>"). The backend's watchlist and menu tables key rows
// by the same kind of user_key.
const GUEST_KEY = 'gallaemallae.guestKey';
const storageKey = owner => `gallaemallae.lists.${owner}`;
export const MAX_QTY = 999;

function guestOwner() {
  let id = readJSON(GUEST_KEY, null);
  if (typeof id !== 'string') {
    id = randomId();
    writeJSON(GUEST_KEY, id);
  }
  return 'guest:' + id;
}

const ownerOf = current => (current?.user ? 'user:' + current.user.id : guestOwner());
const clampQty = qty => Math.min(MAX_QTY, Math.max(1, Math.round(Number(qty) || 1)));

function load(owner) {
  const saved = readJSON(storageKey(owner), {}) ?? {};
  const favorites = Array.isArray(saved.favorites) ? saved.favorites.filter(id => typeof id === 'string') : [];
  const cart = Array.isArray(saved.cart)
    ? saved.cart.filter(line => typeof line?.id === 'string').map(line => ({ id: line.id, qty: clampQty(line.qty) }))
    : [];
  return { owner, favorites, cart };
}

export const lists = createStore(load(ownerOf(session.get())));
export const useLists = () => useStore(lists);

function commit(next) {
  writeJSON(storageKey(next.owner), { favorites: next.favorites, cart: next.cart });
  lists.set(next);
}

session.subscribe(() => {
  const current = session.get();
  const owner = ownerOf(current);
  const previous = lists.get();
  if (owner === previous.owner) return;
  const next = load(owner);
  // Logging in here keeps what was saved as a guest: it moves into the account.
  if (startedHere(current) && previous.owner.startsWith('guest:') && owner.startsWith('user:')) {
    removeKey(storageKey(previous.owner));
    commit({
      owner,
      favorites: [...next.favorites, ...previous.favorites.filter(id => !next.favorites.includes(id))],
      cart: [...next.cart, ...previous.cart.filter(line => !next.cart.some(own => own.id === line.id))],
    });
    return;
  }
  lists.set(next);
});

window.addEventListener('storage', event => {
  if (event.key === storageKey(lists.get().owner)) lists.set(load(lists.get().owner));
});

export function toggleFavorite(id) {
  const state = lists.get();
  const favorites = state.favorites.includes(id)
    ? state.favorites.filter(favorite => favorite !== id)
    : [...state.favorites, id];
  commit({ ...state, favorites });
}

export function addToCart(id, qty = 1) {
  const state = lists.get();
  const line = state.cart.find(item => item.id === id);
  const cart = line
    ? state.cart.map(item => (item.id === id ? { ...item, qty: clampQty(item.qty + qty) } : item))
    : [...state.cart, { id, qty: clampQty(qty) }];
  commit({ ...state, cart });
}

export function setCartQty(id, qty) {
  const state = lists.get();
  commit({ ...state, cart: state.cart.map(item => (item.id === id ? { ...item, qty: clampQty(qty) } : item)) });
}

export function removeFromCart(id) {
  const state = lists.get();
  commit({ ...state, cart: state.cart.filter(item => item.id !== id) });
}
