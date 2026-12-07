import { useState } from "react";
import type { ChangeEvent } from "react";
import { api, ApiError, configureApi, hasTelegramIdentity } from "../api";
import { invalidate, setQueryData, useQuery } from "../query";
import { formatDateTime } from "../format";
import { haptic, openExternal } from "../telegram";
import { Empty, ErrorState, FAVORITES_KEY, Link, PageHeader, RequireTelegram, Skeleton, useFavorites, useToast } from "../components/ui";
import type { Favorite, FavoriteType, Preferences } from "../types";

const TYPE_INFO: Record<FavoriteType, { label: string; icon: string; path: (id: string) => string }> = {
  news: {label: "Yangiliklar", icon: "✉", path: id => "/news/" + id},
  character: {label: "Personajlar", icon: "☺", path: id => "/characters/" + id},
  arc: {label: "Arclar", icon: "⚔", path: id => "/arcs/" + id},
  guide: {label: "Qo‘llanmalar", icon: "☰", path: id => "/guides/" + id},
  video: {label: "Videolar", icon: "▶", path: () => "/videos"},
};

export function Favorites() {
  return <RequireTelegram><FavoritesInner /></RequireTelegram>;
}

function FavoritesInner() {
  const favorites = useFavorites();
  const toast = useToast();
  const [filter, setFilter] = useState<FavoriteType | "">("");
  const remove = async (favorite: Favorite) => {
    try {
      await api.removeFavorite(favorite.id);
      setQueryData<{ items: Favorite[] }>(FAVORITES_KEY, old => ({items: (old?.items ?? []).filter(item => item.id !== favorite.id)}));
      haptic("success");
      toast("Olib tashlandi");
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "Xato", "error");
    }
  };
  const items = (favorites.data?.items ?? []).filter(item => !filter || item.item_type === filter);
  const types = [...new Set((favorites.data?.items ?? []).map(item => item.item_type))];
  return (
    <div className="stack">
      <PageHeader title="Sevimlilar" subtitle="Bot va Mini App’da bir xil saqlanadi" />
      {types.length > 1 ? <div className="chips" role="group" aria-label="Turi">
        <button type="button" className="chip" aria-pressed={!filter} onClick={() => setFilter("")}>Barchasi</button>
        {types.map(type => <button key={type} type="button" className="chip" aria-pressed={filter === type} onClick={() => setFilter(type)}>
          {TYPE_INFO[type].label}</button>)}</div> : null}
      {favorites.loading ? <Skeleton rows={4} /> : favorites.error ? <ErrorState error={favorites.error} retry={favorites.refetch} />
        : !items.length ? <Empty title="Hozircha bo‘sh" text="Personaj, yangilik yoki qo‘llanma sahifasida ☆ tugmasini bosing."
          action={<Link to="/characters" className="btn primary">Personajlarni ko‘rish</Link>} />
          : items.map(item => (
            <div key={item.id} className="row-card">
              <Link to={TYPE_INFO[item.item_type].path(item.item_id)} className="row-link">
                <span className="fav-icon" aria-hidden="true">{TYPE_INFO[item.item_type].icon}</span>
                <span><span className="row-title">{item.title}</span><span className="muted small block">{TYPE_INFO[item.item_type].label}</span></span>
              </Link>
              <button type="button" className="icon-btn" aria-label={`${item.title} — olib tashlash`} onClick={() => remove(item)}>×</button>
            </div>))}
    </div>
  );
}

export function Notifications() {
  return <RequireTelegram><NotificationsInner /></RequireTelegram>;
}

function NotificationsInner() {
  const list = useQuery("me:notifications", () => api.notifications());
  return (
    <div className="stack">
      <PageHeader title="Bildirishnomalar" subtitle="Bot orqali yuborilgan xabarlar" action={<Link to="/settings" className="btn small">Sozlash</Link>} />
      {list.loading ? <Skeleton rows={4} /> : list.error ? <ErrorState error={list.error} retry={list.refetch} />
        : !list.data?.items.length ? <Empty title="Hozircha xabar yo‘q" text="Yangi yangilik yoki promokod chiqsa, bot sizga yozadi." />
          : list.data.items.map(item => (
            <div key={item.id} className="row-card notification">
              <div><p className="row-title">{item.title}</p>{item.body ? <p className="muted small">{item.body}</p> : null}
                <p className="muted small">{formatDateTime(item.created_at)} · {item.status === "sent" ? "yuborildi" : item.status === "pending" ? "navbatda" : "yuborilmadi"}</p></div>
              {item.url ? <button type="button" className="icon-btn" aria-label="Ochish" onClick={() => openExternal(item.url ?? "")}>↗</button> : null}
            </div>))}
    </div>
  );
}

const PREFS: [keyof Preferences, string, string][] = [
  ["news", "Yangiliklar", "Rasmiy va jamoa yangiliklari"],
  ["promocodes", "Yangi promokodlar", "Tasdiqlangan kod chiqishi bilan"],
  ["updates", "O‘yin yangilanishlari", "Versiya va texnik tanaffuslar"],
  ["announcements", "Jamoa e’lonlari", "nteuzb jamoasining muhim xabarlari"],
];

export function Settings() {
  return <RequireTelegram><SettingsInner /></RequireTelegram>;
}

function SettingsInner() {
  const prefs = useQuery("me:prefs", () => api.preferences());
  const toast = useToast();
  const [saving, setSaving] = useState<string | null>(null);
  const toggle = async (key: keyof Preferences) => {
    if (!prefs.data || saving) return;
    setSaving(key);
    try {
      const updated = await api.updatePreferences({[key]: !prefs.data[key]});
      setQueryData("me:prefs", () => updated);
      invalidate("me:profile");
      haptic("select");
      toast("Saqlandi");
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "Saqlab bo‘lmadi", "error");
    } finally {
      setSaving(null);
    }
  };
  return (
    <div className="stack">
      <PageHeader title="Bildirishnoma sozlamalari" subtitle="Bot orqali qaysi xabarlarni olishni tanlang" />
      {prefs.loading ? <Skeleton rows={4} /> : prefs.error ? <ErrorState error={prefs.error} retry={prefs.refetch} /> : (
        <div className="card list">
          {PREFS.map(([key, label, hint]) => (
            <label key={key} className="toggle-row">
              <span><span className="row-title">{label}</span><span className="muted small block">{hint}</span></span>
              <input type="checkbox" role="switch" checked={Boolean(prefs.data?.[key])} disabled={saving !== null} onChange={() => toggle(key)} />
            </label>
          ))}
        </div>)}
      <p className="muted small">Xabarlar faqat botni ishga tushirgan bo‘lsangiz keladi. Bir xil xabar ikki marta yuborilmaydi.</p>
    </div>
  );
}

export function Profile() {
  if (!hasTelegramIdentity()) {
    return <div className="stack"><PageHeader title="Profil" /><RequireTelegram /></div>;
  }
  return <ProfileInner />;
}

function ProfileInner() {
  const me = useQuery("me:profile", () => api.me());
  const toast = useToast();
  const [category, setCategory] = useState("suggestion");
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const send = async (event: { preventDefault(): void }) => {
    event.preventDefault();
    if (message.trim().length < 5) { toast("Kamida 5 ta belgi yozing", "error"); return; }
    setSending(true);
    try {
      await api.feedback(category, message.trim());
      setMessage("");
      haptic("success");
      toast("Rahmat! Xabaringiz jamoaga yetkazildi.");
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "Yuborib bo‘lmadi", "error");
    } finally {
      setSending(false);
    }
  };
  const remove = async () => {
    try {
      await api.deleteAccount();
      configureApi({reset: true});
      invalidate("me:");
      haptic("success");
      toast("Hisobingiz va ma’lumotlaringiz o‘chirildi.");
      setConfirmDelete(false);
      location.hash = "#/";
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "O‘chirib bo‘lmadi", "error");
    }
  };
  if (me.loading) return <Skeleton rows={3} variant="card" />;
  if (me.error || !me.data) return <ErrorState error={me.error} retry={me.refetch} />;
  const user = me.data;
  const initials = (user.first_name ?? "?").slice(0, 1).toUpperCase();
  return (
    <div className="stack">
      <section className="profile-card">
        <div className="avatar" aria-hidden="true">{initials}</div>
        <div><h1>{[user.first_name, user.last_name].filter(Boolean).join(" ") || "Foydalanuvchi"}</h1>
          <p className="muted">{user.username ? "@" + user.username : "Telegram foydalanuvchisi"}</p>
          <p className="muted small">Ro‘yxatdan o‘tgan: {formatDateTime(user.registered_at)}</p></div>
      </section>
      <nav className="card list" aria-label="Profil bo‘limlari">
        <Link to="/favorites" className="list-link"><span>★ Sevimlilar</span><span className="muted">{user.favorites_count} ta ›</span></Link>
        <Link to="/notifications" className="list-link"><span>✉ Bildirishnomalar tarixi</span><span className="muted">›</span></Link>
        <Link to="/settings" className="list-link"><span>🔔 Bildirishnoma sozlamalari</span>
          <span className="muted">{Object.entries(user.preferences).filter(([k, v]) => k !== "updated_at" && v === true).length} ta yoqilgan ›</span></Link>
        <Link to="/arcs" className="list-link"><span>⚔ Arc katalogi</span><span className="muted">›</span></Link>
        <Link to="/videos" className="list-link"><span>▶ Videoqo‘llanmalar</span><span className="muted">›</span></Link>
      </nav>
      <form className="card stack" onSubmit={send}>
        <h2>Fikr yoki xato yuborish</h2>
        <label className="field"><span>Mavzu</span>
          <select value={category} onChange={(event: ChangeEvent<HTMLSelectElement>) => setCategory(event.target.value)}>
            <option value="suggestion">Taklif</option><option value="bug">Xato</option><option value="content">Kontentdagi xato</option><option value="other">Boshqa</option>
          </select></label>
        <label className="field"><span>Xabar</span>
          <textarea value={message} maxLength={2000} rows={4} placeholder="Nimani yaxshilash kerak?"
            onChange={(event: ChangeEvent<HTMLTextAreaElement>) => setMessage(event.target.value)} /></label>
        <p className="muted small">{message.length}/2000</p>
        <button type="submit" className="btn primary" disabled={sending}>{sending ? "Yuborilmoqda…" : "Yuborish"}</button>
      </form>
      <section className="card stack danger-zone">
        <h2>Hisobni o‘chirish</h2>
        <p className="muted small">Profil, sevimlilar, sozlamalar va bildirishnomalar tarixi butunlay o‘chiriladi.</p>
        {confirmDelete ? (
          <div className="actions"><button type="button" className="btn danger" onClick={remove}>Ha, o‘chirilsin</button>
            <button type="button" className="btn" onClick={() => setConfirmDelete(false)}>Bekor qilish</button></div>
        ) : <button type="button" className="btn danger" onClick={() => setConfirmDelete(true)}>Hisobni o‘chirish</button>}
      </section>
    </div>
  );
}
