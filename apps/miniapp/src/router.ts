// Tiny hash router (Telegram Mini Apps are single-page; hash routes survive reloads on any static host).
import { useSyncExternalStore } from "react";

export interface Route { name: string; params: Record<string, string>; query: URLSearchParams; path: string }

const patterns: [string, RegExp][] = [
  ["home", /^\/$/], ["news", /^\/news$/], ["newsItem", /^\/news\/([^/]+)$/], ["promos", /^\/promos$/],
  ["characters", /^\/characters$/], ["character", /^\/characters\/([^/]+)$/], ["arcs", /^\/arcs$/], ["arc", /^\/arcs\/([^/]+)$/],
  ["guides", /^\/guides$/], ["guide", /^\/guides\/([^/]+)$/], ["videos", /^\/videos$/], ["favorites", /^\/favorites$/],
  ["notifications", /^\/notifications$/], ["profile", /^\/profile$/], ["settings", /^\/settings$/], ["search", /^\/search$/],
];

// Telegram opens a Mini App with its launch parameters in the hash (#tgWebAppData=...&tgWebAppVersion=...).
// That is not a route: treat it as the home page.
export const isTelegramLaunchHash = (hash: string): boolean => /(^#?|&)tgWebApp[A-Za-z]*=/.test(hash);

export function parse(hash: string): Route {
  const value = (isTelegramLaunchHash(hash) ? "" : hash.replace(/^#/, "")) || "/";
  const [rawPath, rawQuery = ""] = value.split("?");
  const path = rawPath.startsWith("/") ? rawPath : "/" + rawPath;
  for (const [name, pattern] of patterns) {
    const match = pattern.exec(path);
    if (match) {
      let id = "";
      try { id = match[1] ? decodeURIComponent(match[1]) : ""; } catch { return {name: "notFound", params: {}, query: new URLSearchParams(), path}; }
      return {name, params: id ? {id} : {}, query: new URLSearchParams(rawQuery), path};
    }
  }
  return {name: "notFound", params: {}, query: new URLSearchParams(rawQuery), path};
}

export const href = (path: string): string => "#" + path;

export function navigate(path: string, replace = false): void {
  const target = "#" + path;
  if (replace) history.replaceState(null, "", target);
  else location.hash = target;
  if (replace) window.dispatchEvent(new HashChangeEvent("hashchange"));
}

const subscribe = (cb: () => void) => { window.addEventListener("hashchange", cb); return () => window.removeEventListener("hashchange", cb); };
let cached: { hash: string; route: Route } | null = null;
const snapshot = (): Route => {
  if (!cached || cached.hash !== location.hash) cached = {hash: location.hash, route: parse(location.hash)};
  return cached.route;
};

export function useRoute(): Route {
  return useSyncExternalStore(subscribe, snapshot, () => parse("#/"));
}

export const isRoot = (name: string): boolean => ["home", "news", "characters", "promos", "guides", "profile"].includes(name);
