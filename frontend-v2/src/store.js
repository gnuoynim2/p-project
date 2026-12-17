import { useSyncExternalStore } from 'react';

// localStorage can be full or switched off (private windows). Then the app still works,
// it just forgets on reload.
export function readJSON(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

export function writeJSON(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Not saved; the in-memory value still updates the screen.
  }
}

export function removeKey(key) {
  try {
    localStorage.removeItem(key);
  } catch {
    // Nothing to clean up.
  }
}

export function randomId() {
  try {
    if (crypto.randomUUID) return crypto.randomUUID();
  } catch {
    // Not a secure context: fall through.
  }
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
}

// A value that several components read and that changes outside React (login, other tabs).
export function createStore(initial) {
  let state = initial;
  const listeners = new Set();
  return {
    get: () => state,
    set(next) {
      state = next;
      listeners.forEach(listener => listener());
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

export function useStore(store) {
  return useSyncExternalStore(store.subscribe, store.get, store.get);
}
