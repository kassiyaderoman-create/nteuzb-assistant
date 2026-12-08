import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { ChangeEvent, ReactNode, SyntheticEvent } from "react";
import { api, ApiError, hasTelegramIdentity } from "../api";
import { navigate } from "../router";
import { invalidate, setQueryData, useQuery } from "../query";
import { haptic, openExternal } from "../telegram";
import { safeHttps } from "../format";
import type { Favorite, FavoriteType } from "../types";

// ---------- toast ----------
type Toast = { id: number; text: string; kind: "ok" | "error" };
const ToastContext = createContext<(text: string, kind?: "ok" | "error") => void>(() => undefined);
export const useToast = () => useContext(ToastContext);

export function ToastProvider({children}: { children?: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = (text: string, kind: "ok" | "error" = "ok") => {
    const id = Date.now() + Math.random();
    setToasts(list => [...list.slice(-2), {id, text, kind}]);
    setTimeout(() => setToasts(list => list.filter(t => t.id !== id)), 2600);
  };
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map(t => <div key={t.id} className={"toast " + t.kind}>{t.text}</div>)}
      </div>
    </ToastContext.Provider>
  );
}

// ---------- basics ----------
export function Link({to, className, children, label}: { to: string; className?: string; children?: ReactNode; label?: string }) {
  return <a href={"#" + to} className={className} aria-label={label}>{children}</a>;
}

export function External({url, className = "btn", children}: { url: string | null | undefined; className?: string; children?: ReactNode }) {
  const safe = url && /^https:\/\//.test(url) ? url : null;
  if (!safe) return null;
  return <button type="button" className={className} onClick={() => { haptic("light"); openExternal(safe); }}>{children}</button>;
}

export function Img({src, alt = "", className, fallback}: { src: string | null | undefined; alt?: string; className?: string; fallback?: string | null }) {
  const [failed, setFailed] = useState(false);
  const [useFallback, setUseFallback] = useState(false);
  const [wide, setWide] = useState(false);
  const safe = safeHttps(useFallback ? fallback : src);
  if (!safe || failed) return <div className={"img-fallback " + (className ?? "")} aria-hidden="true"><span>NTE</span></div>;
  // Wide splash art (character standing on the right of a banner) gets the class "wide" so portrait-shaped
  // frames can shift to where the character is instead of cropping the middle of the banner.
  const onLoad = (event: SyntheticEvent<HTMLImageElement>) => {
    const img = event.currentTarget;
    setWide(img.naturalWidth > img.naturalHeight * 1.3);
  };
  const classes = [className, wide ? "wide" : ""].filter(Boolean).join(" ") || undefined;
  return <img src={safe} alt={alt} className={classes} loading="lazy" decoding="async" onLoad={onLoad} onError={() => (fallback && !useFallback ? setUseFallback(true) : setFailed(true))} />;
}

export function PageHeader({title, subtitle, action}: { title: string; subtitle?: string; action?: ReactNode }) {
  return (
    <header className="page-header">
      <div><h1>{title}</h1>{subtitle ? <p className="muted">{subtitle}</p> : null}</div>
      {action}
    </header>
  );
}

export function Skeleton({rows = 4, variant = "row"}: { rows?: number; variant?: "row" | "card" | "grid" }) {
  return (
    <div className={"skeleton-list " + variant} aria-busy="true" aria-label="Yuklanmoqda">
      {Array.from({length: rows}, (_, i) => <div key={i} className={"skeleton " + variant} />)}
    </div>
  );
}

export function ErrorState({error, retry}: { error: unknown; retry?: () => void }) {
  const message = error instanceof ApiError ? error.message : "Ma’lumotni yuklab bo‘lmadi.";
  return (
    <div className="state error" role="alert">
      <div className="state-icon" aria-hidden="true">⚠️</div>
      <p>{message}</p>
      {retry ? <button type="button" className="btn primary" onClick={retry}>Qayta urinish</button> : null}
    </div>
  );
}

export function Empty({title, text, action}: { title: string; text?: string; action?: ReactNode }) {
  return (
    <div className="state">
      <div className="state-icon" aria-hidden="true">✦</div>
      <p className="state-title">{title}</p>
      {text ? <p className="muted">{text}</p> : null}
      {action}
    </div>
  );
}

export function Chips({options, value, onChange, label}: {
  options: { id: string; label: string }[]; value: string; onChange: (id: string) => void; label: string;
}) {
  return (
    <div className="chips" role="group" aria-label={label}>
      {options.map(option => (
        <button key={option.id || "all"} type="button" className="chip" aria-pressed={option.id === value}
          onClick={() => { haptic("select"); onChange(option.id); }}>{option.label}</button>
      ))}
    </div>
  );
}

export function SearchBox({value, onChange, placeholder, autoFocus = false}: {
  value: string; onChange: (value: string) => void; placeholder: string; autoFocus?: boolean;
}) {
  const [text, setText] = useState(value);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => setText(value), [value]);
  return (
    <label className="search">
      <span className="sr-only">{placeholder}</span>
      <span aria-hidden="true" className="search-icon">⌕</span>
      <input type="search" value={text} placeholder={placeholder} maxLength={80} enterKeyHint="search" autoFocus={autoFocus}
        onChange={(event: ChangeEvent<HTMLInputElement>) => {
          const next = event.target.value;
          setText(next);
          if (timer.current) clearTimeout(timer.current);
          timer.current = setTimeout(() => onChange(next.trim()), 350);
        }} />
      {text ? <button type="button" className="search-clear" aria-label="Tozalash" onClick={() => { setText(""); onChange(""); }}>×</button> : null}
    </label>
  );
}

export function Pager({page, pages, onPage}: { page: number; pages: number; onPage: (page: number) => void }) {
  if (pages <= 1) return null;
  return (
    <nav className="pager" aria-label="Sahifalar">
      <button type="button" className="btn" disabled={page <= 1} onClick={() => onPage(page - 1)}>← Oldingi</button>
      <span className="muted">{page} / {pages}</span>
      <button type="button" className="btn" disabled={page >= pages} onClick={() => onPage(page + 1)}>Keyingi →</button>
    </nav>
  );
}

export function RankBadge({rank}: { rank: string | null | undefined }) {
  if (!rank) return null;
  return <span className={"rank rank-" + rank.toLowerCase()} title={rank + " daraja"}>{rank}</span>;
}

// ---------- favourites ----------
export const FAVORITES_KEY = "me:favorites";

export function useFavorites() {
  return useQuery(hasTelegramIdentity() ? FAVORITES_KEY : null, () => api.favorites());
}

export function FavButton({type, id, title, compact = false}: { type: FavoriteType; id: string; title: string; compact?: boolean }) {
  const toast = useToast();
  const favorites = useFavorites();
  const [busy, setBusy] = useState(false);
  if (!hasTelegramIdentity()) return null;
  const existing = favorites.data?.items.find(item => item.item_type === type && item.item_id === id);
  const toggle = async () => {
    if (busy) return;
    setBusy(true);
    try {
      if (existing) {
        await api.removeFavorite(existing.id);
        setQueryData<{ items: Favorite[] }>(FAVORITES_KEY, old => ({items: (old?.items ?? []).filter(item => item.id !== existing.id)}));
        toast("Sevimlilardan olib tashlandi");
      } else {
        const created = await api.addFavorite(type, id, title);
        setQueryData<{ items: Favorite[] }>(FAVORITES_KEY, old => ({items: [created, ...(old?.items ?? [])]}));
        toast("⭐ Sevimlilarga qo‘shildi");
      }
      haptic("success");
      invalidate("me:profile");
    } catch (error) {
      haptic("error");
      toast(error instanceof ApiError ? error.message : "Saqlab bo‘lmadi.", "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <button type="button" className={"fav" + (existing ? " on" : "") + (compact ? " compact" : "")} aria-pressed={Boolean(existing)}
      disabled={busy || favorites.loading} onClick={toggle} aria-label={existing ? "Sevimlilardan olib tashlash" : "Sevimlilarga qo‘shish"}>
      <span aria-hidden="true">{existing ? "★" : "☆"}</span>{compact ? null : existing ? " Saqlangan" : " Saqlash"}
    </button>
  );
}

export function RequireTelegram({children}: { children?: ReactNode }) {
  if (hasTelegramIdentity()) return <>{children}</>;
  return (
    <Empty title="Telegram orqali oching" text="Sevimlilar, bildirishnomalar va profil faqat Telegram ichida ishlaydi."
      action={<External url={`https://t.me/${__BOT_USERNAME__}`} className="btn primary">Botni ochish</External>} />
  );
}

export function useParamsState(path: string, query: URLSearchParams) {
  const get = (name: string) => query.get(name) ?? "";
  const set = (changes: Record<string, string | number | null>) => {
    const next = new URLSearchParams(query);
    for (const [key, value] of Object.entries(changes)) {
      if (value === null || value === "" || (key === "page" && Number(value) === 1)) next.delete(key);
      else next.set(key, String(value));
    }
    if (!("page" in changes)) next.delete("page");
    const search = next.toString();
    navigate(path + (search ? "?" + search : ""), true);
  };
  return {get, set, page: Math.max(1, Number(query.get("page") || 1) || 1)};
}
