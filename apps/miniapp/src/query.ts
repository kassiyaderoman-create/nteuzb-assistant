// Small query cache: stale-while-revalidate, request de-duplication, retries for network errors.
import { useCallback, useEffect, useState } from "react";
import { ApiError } from "./api";

interface Entry { data?: unknown; error?: unknown; at: number; promise?: Promise<unknown> }
const cache = new Map<string, Entry>();
const listeners = new Map<string, Set<() => void>>();
const STALE_MS = 60_000;

function notify(key: string): void { listeners.get(key)?.forEach(cb => cb()); }

async function load<T>(key: string, fn: () => Promise<T>): Promise<T> {
  const entry = cache.get(key) ?? {at: 0};
  if (entry.promise) return entry.promise as Promise<T>;
  const attempt = async (n: number): Promise<T> => {
    try { return await fn(); } catch (error) {
      if (error instanceof ApiError && error.status === 0 && n < 2) {
        await new Promise(r => setTimeout(r, 600 * (n + 1)));
        return attempt(n + 1);
      }
      throw error;
    }
  };
  entry.promise = attempt(0).then(data => {
    cache.set(key, {data, at: Date.now()});
    return data;
  }, error => {
    cache.set(key, {...cache.get(key), error, at: Date.now(), promise: undefined});
    throw error;
  }).finally(() => notify(key));
  cache.set(key, entry);
  return entry.promise as Promise<T>;
}

export function invalidate(prefix: string): void {
  for (const key of [...cache.keys()]) if (key.startsWith(prefix)) { cache.delete(key); notify(key); }
}

export function setQueryData<T>(key: string, update: (old: T | undefined) => T): void {
  cache.set(key, {data: update(cache.get(key)?.data as T | undefined), at: Date.now()});
  notify(key);
}

export interface QueryState<T> { data: T | undefined; error: unknown; loading: boolean; refetch: () => void }

export function useQuery<T>(key: string | null, fn: () => Promise<T>): QueryState<T> {
  const [, force] = useState(0);
  const rerender = useCallback(() => force(n => n + 1), []);
  useEffect(() => {
    if (!key) return;
    const set = listeners.get(key) ?? new Set();
    set.add(rerender);
    listeners.set(key, set);
    const entry = cache.get(key);
    if (!entry || (!entry.promise && Date.now() - entry.at > STALE_MS) || (entry.error && !entry.promise && entry.data === undefined && entry.at === 0)) {
      load(key, fn).catch(() => undefined);
    }
    return () => { set.delete(rerender); };
    // fn is recreated each render; the key identifies the request
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, rerender]);
  const entry = key ? cache.get(key) : undefined;
  const refetch = useCallback(() => {
    if (!key) return;
    cache.set(key, {...cache.get(key), error: undefined, at: 0});
    load(key, fn).catch(() => undefined);
    rerender();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, rerender]);
  return {data: entry?.data as T | undefined, error: entry?.data === undefined ? entry?.error : undefined,
    loading: Boolean(key) && entry?.data === undefined && !entry?.error, refetch};
}
