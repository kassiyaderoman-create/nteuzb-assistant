export interface Page<T> { items: T[]; page: number; per_page: number; total: number; pages: number }
export interface Pair { label: string; value: string }

export interface News {
  id: string; title: string; description: string; category: string; category_label: string; date: string;
  url: string; image: string | null; source_label: string; is_official: boolean;
}
export interface Promo {
  id: string; code: string; status: "active" | "expired" | "unverified"; expiry: string | null; expiry_known: boolean;
  reward: null; source_url: string | null; origin: string; origin_label: string; added: string | null;
}
export interface CatalogItem {
  id: string; catalog_id: string; name: string; rank: string | null; element: string | null; page_url: string | null;
  source_url: string; has_profile: boolean; image: string | null; card_image?: string | null; blurb?: string | null;
  icon?: { sprite: string; x: number; y: number } | null; arc_type?: string | null; stats?: Pair[] | null;
  effects?: string[] | null; stats_source?: string | null; notes?: { role?: string; story?: string; build?: string } | null;
  facts?: Record<string, string> | null; materials_url?: string | null;
}
export interface CharacterProfile {
  name?: string; subtitle?: string; build?: Pair[]; build_source?: string; image?: string; role?: string; damage_type?: string;
  stats?: Pair[]; skills?: Pair[]; story?: { title: string; text: string }[]; affiliation?: string; sources?: string[];
}
export interface CharacterDetail extends CatalogItem {
  profile: CharacterProfile | null;
  related_guides: { id: string; title: string }[];
  related_arcs: { id: string; name: string }[];
}
export interface ArcDetail extends CatalogItem { recommended_for: { id: string; name: string; image: string | null }[] }
export interface GuideStep { title: string | null; text: string | null; image: string | null; image_alt?: string | null }
export interface Guide {
  id: string; title: string; description: string; category: string; category_label: string; image: string | null;
  image_alt?: string | null; page_url: string | null; steps?: GuideStep[]; step_count?: number; aliases: string[];
}
export interface Video {
  id: string; youtube_id: string; title: string; description: string; url: string; thumbnail: string;
  category: string; category_label: string; origin: string;
}
export interface SearchResults {
  query: string;
  results: { characters: CatalogItem[]; arcs: CatalogItem[]; guides: Guide[]; news: News[]; promocodes: Promo[]; videos: Video[] };
  counts: { characters: number; arcs: number; guides: number; news: number; promocodes: number; videos: number };
  total: number;
}
export interface Banner { title: string; description?: string; url: string; image: string | null; start: string; end: string; status: string }
export interface Game { version: string | null; active_banners: Banner[]; banners: Banner[] }
export interface Preferences { news: boolean; promocodes: boolean; updates: boolean; announcements: boolean; updated_at?: string }
export interface User {
  id: number; telegram_id: number; username: string | null; first_name: string | null; last_name: string | null;
  registered_at: string; last_seen_at: string; uses_bot: boolean; uses_miniapp: boolean;
  preferences?: Preferences; favorites_count?: number;
}
export type FavoriteType = "news" | "character" | "arc" | "guide" | "video";
export interface Favorite { id: number; item_type: FavoriteType; item_id: string; title: string; created_at: string }
export interface Notification { id: number; kind: string; title: string; body: string; url: string | null; status: string; created_at: string }
