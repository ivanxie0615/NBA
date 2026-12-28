"use client";

import { useSyncExternalStore } from "react";

import { DailyStore, STORAGE_KEY } from "./storage";

// One store per page load, shared by every component; `version` moves whenever it changes.
let store: DailyStore | null = null;
let version = 0;
const listeners = new Set<() => void>();

function bump() {
  version += 1;
  listeners.forEach((l) => l());
}

function onStorage(e: StorageEvent) {
  if (e.key !== null && e.key !== STORAGE_KEY) return;
  store?.refresh();
  bump();
}

function subscribe(listener: () => void) {
  if (!listeners.size) window.addEventListener("storage", onStorage);
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
    if (!listeners.size) window.removeEventListener("storage", onStorage);
  };
}

export function dailyStore(): DailyStore {
  store ??= new DailyStore();
  return store;
}

/** Change the store and tell the page. */
export function updateStore<T>(change: (s: DailyStore) => T): T {
  const out = change(dailyStore());
  bump();
  return out;
}

/** The visitor's saved game, or null on the server and while hydrating. */
export function useDailyStore(): DailyStore | null {
  const v = useSyncExternalStore(
    subscribe,
    () => version,
    () => -1,
  );
  return v < 0 ? null : dailyStore();
}
