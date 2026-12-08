// API client. Identity = short-lived access token obtained from Telegram initData;
// the token lives in memory only (never localStorage). On 401 it re-authenticates once.
import { initData } from "./telegram";
import type { ArcDetail, CatalogItem, CharacterDetail, Favorite, FavoriteType, Game, Guide, News, Notification, Page,
  Preferences, Promo, SearchResults, User, Video } from "./types";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message); }
}

type Fetch = typeof fetch;
let fetchImpl: Fetch = (...args) => fetch(...args);
let base = __API_URL__;
let token: { value: string; expires: number } | null = null;
let loginPromise: Promise<User> | null = null;
let currentUser: User | null = null;

export function configureApi(options: { fetch?: Fetch; baseUrl?: string; reset?: boolean }): void {
  if (options.fetch) fetchImpl = options.fetch;
  if (options.baseUrl) base = options.baseUrl;
  if (options.reset) { token = null; loginPromise = null; currentUser = null; }
}

async function raw<T>(path: string, init: RequestInit = {}, auth = false): Promise<T> {
  const headers: Record<string, string> = {accept: "application/json"};
  if (init.body) headers["content-type"] = "application/json";
  if (auth && token) headers.authorization = "Bearer " + token.value;
  let response: Response;
  try {
    response = await fetchImpl(base + path, {...init, headers, credentials: "omit"});
  } catch {
    throw new ApiError(0, "network", "Internet aloqasini tekshiring va qayta urinib ko‘ring.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = (data as { error?: { code?: string; message?: string } }).error ?? {};
    throw new ApiError(response.status, error.code ?? "error", error.message ?? "Xato yuz berdi.");
  }
  return data as T;
}

/** Share-card picture made by the API (sharp arc card art, with the icon as its own fallback). */
export function mediaUrl(kind: "character" | "arc", id: string): string {
  return base + "/api/v1/media/" + kind + "/" + encodeURIComponent(id) + ".jpg";
}

export function hasTelegramIdentity(): boolean {
  return initData().length > 0;
}

export function getCurrentUser(): User | null {
  return currentUser;
}

export async function login(force = false): Promise<User> {
  if (!hasTelegramIdentity()) throw new ApiError(401, "no_telegram", "Shaxsiy bo‘limlar uchun Mini App’ni Telegram bot orqali oching.");
  if (!force && token && token.expires * 1000 > Date.now() + 30_000 && currentUser) return currentUser;
  if (!loginPromise) {
    loginPromise = raw<{ access_token: string; expires_at: number; user: User }>("/api/v1/auth/telegram",
      {method: "POST", body: JSON.stringify({init_data: initData()})})
      .then(result => {
        token = {value: result.access_token, expires: result.expires_at};
        currentUser = result.user;
        return result.user;
      })
      .finally(() => { loginPromise = null; });
  }
  return loginPromise;
}

async function authed<T>(path: string, init: RequestInit = {}): Promise<T> {
  await login();
  try {
    return await raw<T>(path, init, true);
  } catch (error) {
    if (error instanceof ApiError && error.status === 401 && error.code === "invalid_token") {
      await login(true);
      return raw<T>(path, init, true);
    }
    throw error;
  }
}

const qs = (params: Record<string, string | number | undefined | null>): string => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  const text = search.toString();
  return text ? "?" + text : "";
};

export const api = {
  news: (p: { page?: number; q?: string; category?: string; per_page?: number; sort?: string }) =>
    raw<Page<News> & { categories: { id: string; label: string }[] }>("/api/v1/news" + qs(p)),
  newsItem: (id: string) => raw<News>("/api/v1/news/" + encodeURIComponent(id)),
  promocodes: () => raw<{ items: Promo[]; counts: Record<string, number> }>("/api/v1/promocodes"),
  characters: (p: { page?: number; q?: string; rank?: string; element?: string; per_page?: number }) =>
    raw<Page<CatalogItem> & { facets: { ranks: string[]; elements: string[] } }>("/api/v1/characters" + qs({sort: "name", ...p})),
  character: (id: string) => raw<CharacterDetail>("/api/v1/characters/" + encodeURIComponent(id)),
  arcs: (p: { page?: number; q?: string; rank?: string; type?: string; per_page?: number }) =>
    raw<Page<CatalogItem> & { facets: { ranks: string[]; types: string[] } }>("/api/v1/arcs" + qs({sort: "name", ...p})),
  arc: (id: string) => raw<ArcDetail>("/api/v1/arcs/" + encodeURIComponent(id)),
  guides: (p: { page?: number; q?: string; category?: string; per_page?: number }) =>
    raw<Page<Guide> & { categories: { id: string; label: string }[] }>("/api/v1/guides" + qs(p)),
  guide: (id: string) => raw<Guide>("/api/v1/guides/" + encodeURIComponent(id)),
  videos: (p: { page?: number; q?: string; category?: string; per_page?: number }) => raw<Page<Video>>("/api/v1/videos" + qs(p)),
  game: () => raw<Game>("/api/v1/game/version"),
  search: (q: string, limit = 6) => raw<SearchResults>("/api/v1/search" + qs({q, limit})),

  me: () => authed<User & { preferences: Preferences; favorites_count: number }>("/api/v1/users/me"),
  deleteAccount: () => authed<{ deleted: boolean }>("/api/v1/users/me", {method: "DELETE"}),
  preferences: () => authed<Preferences>("/api/v1/users/me/preferences"),
  updatePreferences: (changes: Partial<Preferences>) =>
    authed<Preferences>("/api/v1/users/me/preferences", {method: "PATCH", body: JSON.stringify(changes)}),
  favorites: () => authed<{ items: Favorite[] }>("/api/v1/users/me/favorites"),
  addFavorite: (item_type: FavoriteType, item_id: string, title: string) =>
    authed<Favorite>("/api/v1/users/me/favorites", {method: "POST", body: JSON.stringify({item_type, item_id, title: title.slice(0, 200)})}),
  removeFavorite: (id: number) => authed<{ deleted: boolean }>("/api/v1/users/me/favorites/" + id, {method: "DELETE"}),
  notifications: () => authed<{ items: Notification[] }>("/api/v1/users/me/notifications"),
  feedback: (category: string, message: string) =>
    authed<{ id: number }>("/api/v1/feedback", {method: "POST", body: JSON.stringify({category, message})}),
  event: (kind: string, item_type?: string, item_id?: string) => {
    if (!hasTelegramIdentity()) return;
    authed("/api/v1/users/me/events", {method: "POST", body: JSON.stringify({kind, item_type, item_id})}).catch(() => undefined);
  },
};
