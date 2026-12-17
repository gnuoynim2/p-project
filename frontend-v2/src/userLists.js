import { createStore, randomId, readJSON, removeKey, useStore, writeJSON } from './store';
import { DEMO_AUTH, apiRequest, expireSession, onLogOut, session, startedHere } from './auth';

// Favorites and the cart belong to one owner: a logged-in account ("user:<id>") or this
// browser ("guest:<uuid>"). This browser keeps a copy under gallaemallae.lists.<owner>.
//
// Demo accounts (no VITE_API_URL): that copy is all there is.
// Backend accounts: the backend keeps each account's lists, so they show up in any browser
// the account logs in from. The copy is shown until the backend answers, and
//  - the lists are fetched on log-in, on page load and when the window comes back to the
//    front (GET /api/me/lists);
//  - a change shows at once and is sent in the background, a whole list at a time
//    (PUT /api/me/favorites, PUT /api/me/cart). Lists whose changes the backend has not
//    confirmed are marked `unsaved` in the copy and sent again, also after a reload;
//  - tabs of one browser share the copy. The tab where you logged in fetches and moves the
//    guest lists into the account; other tabs follow the copy it writes.

const GUEST_KEY = 'gallaemallae.guestKey';
const storageKey = owner => `gallaemallae.lists.${owner}`;
export const MAX_QTY = 999;
const LISTS = ['favorites', 'cart'];
const PUT_PATH = { favorites: '/api/me/favorites', cart: '/api/me/cart' };
const SEND_DELAY = 300; // ms. Quick clicks (수량 +, +, +) go out as one request.
const REFRESH_GAP = 10_000; // ms. Fetch again on focus at most this often.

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
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function cleanLists(saved) {
  const favorites = Array.isArray(saved?.favorites)
    ? [...new Set(saved.favorites.filter(id => typeof id === 'string'))]
    : [];
  const cart = [];
  for (const line of Array.isArray(saved?.cart) ? saved.cart : []) {
    if (typeof line?.id === 'string' && !cart.some(own => own.id === line.id)) {
      cart.push({ id: line.id, qty: clampQty(line.qty) });
    }
  }
  return { favorites, cart };
}

function readCopy(owner) {
  const saved = readJSON(storageKey(owner), null) ?? {};
  return {
    ...cleanLists(saved),
    unsaved: Array.isArray(saved.unsaved) ? saved.unsaved.filter(list => LISTS.includes(list)) : [],
    checked: saved.checked === true, // written by a tab that had fetched from the backend
  };
}

function load(owner) {
  const { favorites, cart } = readCopy(owner);
  return { owner, favorites, cart };
}

// Items of `extra` that `base` lacks go to the end; quantities already in `base` stay.
function union(list, base, extra) {
  if (list === 'favorites') return [...base, ...extra.filter(id => !base.includes(id))];
  return [...base, ...extra.filter(line => !base.some(own => own.id === line.id))];
}
const merged = (base, extra) => ({
  ...base,
  favorites: union('favorites', base.favorites, extra.favorites),
  cart: union('cart', base.cart, extra.cart),
});

// One change, kept as a step rather than a result so it can be replayed onto lists that
// arrive from the backend after it was made.
function applyChange(value, change) {
  const { kind, id } = change;
  if (kind === 'favorite') {
    if (change.on === value.includes(id)) return value;
    return change.on ? [...value, id] : value.filter(own => own !== id);
  }
  const line = value.find(own => own.id === id);
  if (kind === 'remove') return line ? value.filter(own => own.id !== id) : value;
  if (kind === 'qty' && !line) return value;
  const qty = clampQty(kind === 'add' && line ? line.qty + change.qty : change.qty);
  return line ? value.map(own => (own.id === id ? { ...own, qty } : own)) : [...value, { id, qty }];
}

export const lists = createStore(load(ownerOf(session.get())));
export const useLists = () => useStore(lists);

// For the screen: 'idle', 'loading' (first fetch after log-in or page load),
// 'load-failed' or 'save-failed', with the reason in message.
export const syncState = createStore({ status: 'idle', message: '' });
export const useSyncState = () => useStore(syncState);
function setSync(status, message = '') {
  const now = syncState.get();
  if (now.status !== status || now.message !== message) syncState.set({ status, message });
}

// This tab's connection to one backend log-in. null for guests and demo accounts.
let link = null;

function startLink(current, guest) {
  const owner = ownerOf(current);
  link = {
    owner,
    token: current.token,
    verified: false, // has seen the backend's lists since this log-in or page load
    fetching: false,
    lastFetch: 0,
    otherTabWrote: false, // another tab wrote the copy while a fetch was out
    guest, // guest lists to move into the account once the backend's lists are in
    early: [], // changes made before `verified`, replayed onto the backend's lists
    unsaved: new Set(readCopy(owner).unsaved),
    edits: { favorites: 0, cart: 0 }, // change counters: tell replies that are out of date
    timers: {},
    sending: {},
  };
}

function stopLink() {
  LISTS.forEach(list => clearTimeout(link.timers[list]));
  link = null;
  setSync('idle');
}

function commit(next) {
  const copy = { favorites: next.favorites, cart: next.cart };
  if (link?.owner === next.owner) {
    if (link.unsaved.size) copy.unsaved = [...link.unsaved];
    if (link.verified) copy.checked = true;
  }
  writeJSON(storageKey(next.owner), copy);
  lists.set(next);
}

function edit(change) {
  const state = lists.get();
  const value = applyChange(state[change.list], change);
  if (same(value, state[change.list])) return;
  const l = link;
  if (l && !l.verified) l.early.push(change);
  if (l?.verified) {
    l.edits[change.list] += 1;
    l.unsaved.add(change.list);
  }
  commit({ ...state, [change.list]: value });
  if (l?.verified) schedule(l, change.list);
}

export function toggleFavorite(id) {
  edit({ list: 'favorites', kind: 'favorite', id, on: !lists.get().favorites.includes(id) });
}
export const addToCart = (id, qty = 1) => edit({ list: 'cart', kind: 'add', id, qty });
export const setCartQty = (id, qty) => edit({ list: 'cart', kind: 'qty', id, qty });
export const removeFromCart = id => edit({ list: 'cart', kind: 'remove', id });

async function fetchLists(l) {
  if (l.fetching) return;
  l.fetching = true;
  l.otherTabWrote = false;
  const editsAtStart = { ...l.edits };
  if (!l.verified) setSync('loading');
  let data;
  try {
    data = await apiRequest('/api/me/lists', { token: l.token });
  } catch (error) {
    if (l !== link) return;
    l.fetching = false;
    if (error.status === 401) expireSession(l.token);
    else if (!l.verified) setSync('load-failed', error.message);
    return;
  }
  if (l !== link) return;
  l.fetching = false;
  l.lastFetch = Date.now();
  if (!Array.isArray(data?.favorites) || !Array.isArray(data?.cart)) {
    if (!l.verified) setSync('load-failed', '서버 응답 형식이 맞지 않아요. 백엔드의 /api/me/lists 응답을 확인해 주세요.');
    return;
  }
  const copy = readCopy(l.owner);
  // A tab that had the backend's lists wrote the copy meanwhile: it is at least as new as this reply.
  settle(l, l.otherTabWrote && copy.checked ? copy : cleanLists(data), editsAtStart, copy.unsaved);
}

// `server` matches the backend. Lists changed here since `editsAtStart` or not yet sent
// (here or in another tab) keep what is on screen. The others take the backend's lists,
// plus the guest lists and the early changes, and are sent if that differs.
function settle(l, server, editsAtStart, unsavedInCopy) {
  const state = lists.get();
  const next = { owner: l.owner };
  for (const list of LISTS) {
    if (l.edits[list] !== editsAtStart[list] || l.unsaved.has(list) || unsavedInCopy.includes(list)) {
      next[list] = state[list];
      continue;
    }
    let value = server[list];
    if (l.guest) value = union(list, value, l.guest[list]);
    for (const change of l.early) if (change.list === list) value = applyChange(value, change);
    next[list] = value;
    if (!same(value, server[list])) {
      l.edits[list] += 1;
      l.unsaved.add(list);
    }
  }
  l.early = [];
  l.verified = true;
  if (l.guest) {
    removeKey(storageKey(l.guest.owner)); // now part of the account
    l.guest = null;
  }
  commit(next);
  setSync('idle');
  l.unsaved.forEach(list => send(l, list));
}

function schedule(l, list) {
  clearTimeout(l.timers[list]);
  l.timers[list] = setTimeout(() => send(l, list), SEND_DELAY);
}

async function send(l, list) {
  clearTimeout(l.timers[list]);
  if (l !== link || !l.verified || !l.unsaved.has(list) || l.sending[list]) return;
  const editsAtSend = l.edits[list];
  const request = apiRequest(PUT_PATH[list], { method: 'PUT', token: l.token, body: { [list]: lists.get()[list] } });
  l.sending[list] = request;
  try {
    await request;
  } catch (error) {
    if (l !== link) return;
    l.sending[list] = null;
    if (error.status === 401) expireSession(l.token);
    else setSync('save-failed', error.message);
    return;
  }
  if (l !== link) return;
  l.sending[list] = null;
  if (l.edits[list] === editsAtSend) {
    l.unsaved.delete(list);
    commit(lists.get()); // drops the mark and refreshes the copy other tabs read
  } else {
    send(l, list); // changed again while this one was on its way
  }
  if (l.unsaved.size === 0 && syncState.get().status === 'save-failed') setSync('idle');
}

// The "다시 시도" button, and coming back online.
export function retrySync() {
  const l = link;
  if (!l) return;
  if (!l.verified) fetchLists(l);
  else l.unsaved.forEach(list => send(l, list));
}

// Back in front: pick up changes made in other browsers, unless this tab has some on the way.
function refresh() {
  const l = link;
  if (!l || l.fetching || document.visibilityState !== 'visible') return;
  if (l.verified && (l.unsaved.size > 0 || Date.now() - l.lastFetch < REFRESH_GAP)) return;
  fetchLists(l);
}

session.subscribe(() => {
  const current = session.get();
  const owner = ownerOf(current);
  const previous = lists.get();
  if (link && (link.owner !== owner || link.token !== current?.token)) stopLink();

  if (!current?.user) {
    if (owner === previous.owner) return;
    // A backend account's copy leaves with the log-in. Demo accounts live in this browser.
    if (!DEMO_AUTH && previous.owner.startsWith('user:')) removeKey(storageKey(previous.owner));
    lists.set(load(owner));
    return;
  }

  const fromGuest = startedHere(current) && previous.owner.startsWith('guest:');
  if (DEMO_AUTH) {
    if (owner === previous.owner) return;
    if (fromGuest) {
      // Logging in here keeps what was saved as a guest: it moves into the account.
      removeKey(storageKey(previous.owner));
      commit(merged(load(owner), previous));
    } else {
      lists.set(load(owner));
    }
    return;
  }

  if (link) return; // the same log-in as before
  const guest = fromGuest && (previous.favorites.length > 0 || previous.cart.length > 0) ? previous : null;
  startLink(current, guest);
  const copy = load(owner);
  lists.set(guest ? merged(copy, guest) : copy); // until the backend answers
  if (startedHere(current)) fetchLists(link); // other tabs follow its copy, or fetch when focused
});

// Log-out: send what is still on its way while the token works.
onLogOut(current => {
  const l = link;
  if (!l || l.token !== current?.token || !l.verified) return null;
  return Promise.allSettled([...l.unsaved].map(list => {
    clearTimeout(l.timers[list]);
    const body = { [list]: lists.get()[list] };
    return Promise.resolve(l.sending[list]).catch(() => {})
      .then(() => apiRequest(PUT_PATH[list], { method: 'PUT', token: l.token, body }));
  }));
});

window.addEventListener('storage', event => {
  const owner = lists.get().owner;
  if (event.key !== storageKey(owner)) return;
  const copy = readCopy(owner);
  const l = link?.owner === owner ? link : null;
  if (l?.verified && !copy.checked) return; // from a tab that has not heard from the backend yet
  lists.set({ owner, favorites: copy.favorites, cart: copy.cart });
  if (!l) return;
  if (l.fetching) l.otherTabWrote = true;
  else if (!l.verified && copy.checked) settle(l, copy, { ...l.edits }, copy.unsaved);
});

window.addEventListener('online', retrySync);
window.addEventListener('focus', refresh);
document.addEventListener('visibilitychange', refresh);

// Opened while logged in to a backend account: the copy shows first, then the backend's lists.
if (!DEMO_AUTH && session.get()?.user) {
  startLink(session.get(), null);
  fetchLists(link);
}
