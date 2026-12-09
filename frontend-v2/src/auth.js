import { createStore, randomId, readJSON, removeKey, useStore, writeJSON } from './store';

// With VITE_API_URL set, accounts live on the backend, and favorites and the cart follow
// the account to any browser (README: 서버 연결). Without it, accounts are kept in this
// browser only. That is a demo, not real security.
const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/+$/, '');
export const DEMO_AUTH = API === '';

const SESSION_KEY = 'gallaemallae.session';
const USERS_KEY = 'gallaemallae.demoUsers';
const TAB = randomId(); // tells log-ins made in this tab apart from ones that arrive from other tabs

// { user: { id, name, email }, token, tab } or null
export const session = createStore(readJSON(SESSION_KEY, null));
export const useSession = () => useStore(session);
export const startedHere = current => current?.tab === TAB;

// 'expired' once the backend stops accepting the saved log-in; cleared by the next log-in.
export const authNotice = createStore(null);
export const useAuthNotice = () => useStore(authNotice);
export const dismissAuthNotice = () => authNotice.set(null);

window.addEventListener('storage', event => {
  if (event.key === SESSION_KEY) session.set(readJSON(SESSION_KEY, null));
});

export class AuthError extends Error {}

// A failed backend call. status is the HTTP status, or 0 when the server could not be reached.
export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export async function apiRequest(path, { method = 'GET', body, token } = {}) {
  const headers = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (token) headers.Authorization = 'Bearer ' + token;
  let response;
  try {
    response = await fetch(API + path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, '서버에 연결하지 못했어요. 인터넷 연결을 확인한 뒤 다시 시도해 주세요.');
  }
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    // The backend explains 4xx answers in { message }; anything else gets a general line.
    const explained = response.status < 500 && typeof data?.message === 'string' && data.message;
    throw new ApiError(response.status,
      explained || `서버가 요청을 처리하지 못했어요 (${response.status}). 잠시 뒤 다시 시도해 주세요.`);
  }
  return data;
}

function begin({ user, token = null }) {
  const next = { user: { id: String(user.id), name: user.name, email: user.email }, token, tab: TAB };
  writeJSON(SESSION_KEY, next);
  authNotice.set(null);
  session.set(next);
  return next.user;
}

// Called with the session that is ending, before it ends. userLists uses this to send
// changes that are still on their way while the token works.
const beforeLogOut = new Set();
export function onLogOut(callback) {
  beforeLogOut.add(callback);
}

export function logOut() {
  const current = session.get();
  const sending = [...beforeLogOut].map(callback => callback(current));
  removeKey(SESSION_KEY);
  session.set(null);
  if (!DEMO_AUTH && current?.token) {
    Promise.allSettled(sending)
      .then(() => apiRequest('/api/auth/logout', { method: 'POST', token: current.token }))
      .catch(() => {}); // the token expires on its own if this does not arrive
  }
}

// The backend answered 401 to the saved token (expired, or the database was reset).
export function expireSession(token) {
  if (session.get()?.token !== token) return;
  removeKey(SESSION_KEY);
  authNotice.set('expired');
  session.set(null);
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function checkFields(mode, { name = '', email = '', password = '', confirm = '' }) {
  const errors = {};
  if (mode === 'signup') {
    if (!name.trim()) errors.name = '이름을 입력해 주세요.';
    else if (name.trim().length > 20) errors.name = '이름은 20자까지 쓸 수 있어요.';
  }
  if (!email.trim()) errors.email = '이메일을 입력해 주세요.';
  else if (!EMAIL.test(email.trim())) errors.email = '이메일 형식이 맞지 않아요. 예: name@example.com';
  if (!password) errors.password = '비밀번호를 입력해 주세요.';
  else if (mode === 'signup' && password.length < 8) errors.password = '비밀번호는 8자 이상이어야 해요.';
  else if (mode === 'signup' && password.length > 128) errors.password = '비밀번호는 128자까지 쓸 수 있어요.';
  if (mode === 'signup') {
    if (!confirm) errors.confirm = '비밀번호를 한 번 더 입력해 주세요.';
    else if (confirm !== password) errors.confirm = '비밀번호가 서로 달라요. 다시 확인해 주세요.';
  }
  return errors;
}

const normalEmail = email => email.trim().toLowerCase();

async function digest(text) {
  const bytes = new TextEncoder().encode(text);
  if (globalThis.crypto?.subtle) {
    const hash = await crypto.subtle.digest('SHA-256', bytes);
    return [...new Uint8Array(hash)].map(byte => byte.toString(16).padStart(2, '0')).join('');
  }
  // FNV-1a, only where the browser has no Web Crypto (plain http on a LAN address).
  let h = 2166136261;
  for (const byte of bytes) h = Math.imul(h ^ byte, 16777619) >>> 0;
  return 'fnv' + h.toString(16);
}

async function authRequest(path, body) {
  let data;
  try {
    data = await apiRequest(path, { method: 'POST', body });
  } catch (error) {
    if (error.status === 409) throw new AuthError('이미 가입한 이메일이에요. 로그인해 주세요.');
    if (error.status === 401) throw new AuthError('이메일이나 비밀번호가 맞지 않아요.');
    throw new AuthError(error.message);
  }
  if (!data?.user?.id || typeof data.token !== 'string') {
    throw new AuthError('서버 응답에 사용자 정보가 없어요. 백엔드 응답 형식을 확인해 주세요.');
  }
  return data;
}

export async function signUp({ name, email, password }) {
  if (!DEMO_AUTH) return begin(await authRequest('/api/auth/signup', { name: name.trim(), email: normalEmail(email), password }));
  const users = readJSON(USERS_KEY, {});
  const key = normalEmail(email);
  if (users[key]) throw new AuthError('이미 가입한 이메일이에요. 로그인해 주세요.');
  const salt = randomId();
  const user = { id: randomId(), name: name.trim(), email: key };
  users[key] = { ...user, salt, hash: await digest(salt + password) };
  writeJSON(USERS_KEY, users);
  return begin({ user });
}

export async function logIn({ email, password }) {
  if (!DEMO_AUTH) return begin(await authRequest('/api/auth/login', { email: normalEmail(email), password }));
  const record = readJSON(USERS_KEY, {})[normalEmail(email)];
  if (!record || record.hash !== await digest(record.salt + password)) {
    throw new AuthError('이메일이나 비밀번호가 맞지 않아요.');
  }
  return begin({ user: record });
}
