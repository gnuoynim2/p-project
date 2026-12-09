import { createStore, randomId, readJSON, removeKey, useStore, writeJSON } from './store';

// With VITE_API_URL set, sign-up and log-in go to the backend (README: 로그인 API).
// Without it, accounts are kept in this browser only. That is a demo, not real security.
const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/+$/, '');
export const DEMO_AUTH = API === '';

const SESSION_KEY = 'gallaemallae.session';
const USERS_KEY = 'gallaemallae.demoUsers';
const TAB = randomId(); // tells log-ins made in this tab apart from ones that arrive from other tabs

// { user: { id, name, email }, token, tab } or null
export const session = createStore(readJSON(SESSION_KEY, null));
export const useSession = () => useStore(session);
export const startedHere = current => current?.tab === TAB;

window.addEventListener('storage', event => {
  if (event.key === SESSION_KEY) session.set(readJSON(SESSION_KEY, null));
});

export class AuthError extends Error {}

function begin({ user, token = null }) {
  const next = { user: { id: String(user.id), name: user.name, email: user.email }, token, tab: TAB };
  writeJSON(SESSION_KEY, next);
  session.set(next);
  return next.user;
}

export function logOut() {
  removeKey(SESSION_KEY);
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

async function post(path, body) {
  let response;
  try {
    response = await fetch(API + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
  } catch {
    throw new AuthError('서버에 연결하지 못했어요. 인터넷 연결을 확인한 뒤 다시 시도해 주세요.');
  }
  if (response.status === 409) throw new AuthError('이미 가입한 이메일이에요. 로그인해 주세요.');
  if (response.status === 401) throw new AuthError('이메일이나 비밀번호가 맞지 않아요.');
  if (!response.ok) throw new AuthError(`서버가 요청을 처리하지 못했어요 (${response.status}). 잠시 뒤 다시 시도해 주세요.`);
  const data = await response.json().catch(() => null);
  if (!data?.user?.id) throw new AuthError('서버 응답에 사용자 정보가 없어요. 백엔드 응답 형식을 확인해 주세요.');
  return data;
}

export async function signUp({ name, email, password }) {
  if (!DEMO_AUTH) return begin(await post('/api/auth/signup', { name: name.trim(), email: normalEmail(email), password }));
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
  if (!DEMO_AUTH) return begin(await post('/api/auth/login', { email: normalEmail(email), password }));
  const record = readJSON(USERS_KEY, {})[normalEmail(email)];
  if (!record || record.hash !== await digest(record.salt + password)) {
    throw new AuthError('이메일이나 비밀번호가 맞지 않아요.');
  }
  return begin({ user: record });
}
