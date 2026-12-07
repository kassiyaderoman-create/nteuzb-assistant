import { api, getCurrentUser, hasTelegramIdentity, login } from "../api";
import { useQuery } from "../query";
import { formatDateTime, formatDay } from "../format";
import { Empty, ErrorState, Img, Link, RankBadge, Skeleton } from "../components/ui";

const QUICK = [
  ["/news", "Yangiliklar", "✉"], ["/promos", "Promokodlar", "🎁"], ["/characters", "Personajlar", "☺"], ["/arcs", "Arc katalogi", "⚔"],
  ["/guides", "Qo‘llanmalar", "☰"], ["/videos", "Videolar", "▶"], ["/favorites", "Sevimlilar", "★"], ["/settings", "Bildirishnoma", "🔔"],
] as const;

export function Home() {
  const me = useQuery(hasTelegramIdentity() ? "me:login" : null, () => login());
  const news = useQuery("news:home", () => api.news({per_page: 4}));
  const promos = useQuery("promos", () => api.promocodes());
  const characters = useQuery("characters:home", () => api.characters({per_page: 100}));
  const guides = useQuery("guides:home", () => api.guides({category: "mission", per_page: 3}));
  const game = useQuery("game", () => api.game());
  const name = (me.data ?? getCurrentUser())?.first_name;
  const active = promos.data?.items.filter(item => item.status === "active") ?? [];
  const featured = characters.data?.items.filter(item => item.image).slice(0, 8) ?? [];
  const lead = news.data?.items[0];

  return (
    <div className="stack-lg">
      <section className="hero">
        <p className="eyebrow">Neverness to Everness · o‘zbekcha</p>
        <h1>{name ? `Salom, ${name}!` : "Xush kelibsiz!"}</h1>
        <p className="muted">Yangiliklar, tasdiqlangan promokodlar, personajlar va qo‘llanmalar — bir joyda.</p>
        {game.data?.version ? <p className="hero-meta"><span className="pill glow">Versiya {game.data.version}</span>
          {game.data.active_banners.length ? <span className="pill">{game.data.active_banners.length} ta faol banner</span> : null}</p> : null}
      </section>

      <Link to="/search" className="search-entry">
        <span aria-hidden="true">⌕</span><span>Personaj, Arc, qo‘llanma yoki promokod qidirish</span>
      </Link>

      <nav className="quick" aria-label="Tezkor o‘tish">
        {QUICK.map(([path, label, icon]) => (
          <Link key={path} to={path} className="quick-item"><span aria-hidden="true">{icon}</span>{label}</Link>
        ))}
      </nav>

      <section>
        <div className="section-head"><h2>So‘nggi yangilik</h2><Link to="/news" className="more">Barchasi →</Link></div>
        {news.loading ? <Skeleton rows={1} variant="card" /> : news.error ? <ErrorState error={news.error} retry={news.refetch} />
          : lead ? (
            <Link to={"/news/" + lead.id} className="feature-card">
              <Img src={lead.image} className="feature-img" />
              <div className="feature-body"><span className="pill">{lead.category_label}</span><h3>{lead.title}</h3>
                <p className="muted">{formatDay(lead.date)}</p></div>
            </Link>) : <Empty title="Hozircha yangilik yo‘q" />}
        {news.data?.items.slice(1, 4).map(item => (
          <Link key={item.id} to={"/news/" + item.id} className="row-card">
            <div><p className="row-title">{item.title}</p><p className="muted small">{item.category_label} · {formatDay(item.date)}</p></div>
            <span aria-hidden="true">›</span>
          </Link>
        ))}
      </section>

      <section>
        <div className="section-head"><h2>Faol promokodlar</h2><Link to="/promos" className="more">Barchasi →</Link></div>
        {promos.loading ? <Skeleton rows={2} /> : promos.error ? <ErrorState error={promos.error} retry={promos.refetch} />
          : active.length ? active.slice(0, 3).map(item => (
            <Link key={item.id} to="/promos" className="row-card code-row">
              <code>{item.code}</code><span className="muted small">{item.expiry ? formatDay(item.expiry) + " gacha" : "Muddati ko‘rsatilmagan"}</span>
            </Link>)) : <Empty title="Hozircha faol promokod yo‘q" text="Yangi kod chiqsa, bot orqali xabar beramiz." />}
      </section>

      {game.data?.active_banners.length ? (
        <section>
          <div className="section-head"><h2>Faol bannerlar</h2></div>
          <div className="hscroll">
            {game.data.active_banners.map(banner => (
              <div key={banner.title} className="banner-card">
                <Img src={banner.image} className="banner-img" alt={banner.title} />
                <p className="row-title">{banner.title}</p>
                <p className="muted small">{formatDateTime(banner.end)} gacha</p>
              </div>
            ))}
          </div>
        </section>) : null}

      <section>
        <div className="section-head"><h2>Personajlar</h2><Link to="/characters" className="more">Barchasi →</Link></div>
        {characters.loading ? <Skeleton rows={4} variant="grid" /> : characters.error ? <ErrorState error={characters.error} retry={characters.refetch} /> : (
          <div className="hscroll">
            {featured.map(item => (
              <Link key={item.id} to={"/characters/" + item.id} className="portrait">
                <Img src={item.image} alt="" className="portrait-img" /><RankBadge rank={item.rank} /><span>{item.name}</span>
              </Link>
            ))}
          </div>)}
      </section>

      <section>
        <div className="section-head"><h2>Missiya yechimlari</h2><Link to="/guides?category=mission" className="more">Barchasi →</Link></div>
        {guides.loading ? <Skeleton rows={3} /> : guides.error ? <ErrorState error={guides.error} retry={guides.refetch} />
          : guides.data?.items.map(item => (
            <Link key={item.id} to={"/guides/" + item.id} className="row-card with-thumb">
              <Img src={item.image} className="thumb" /><div><p className="row-title">{item.title}</p>
                <p className="muted small">{item.step_count} qadam · {item.category_label}</p></div>
            </Link>))}
      </section>
      <p className="footnote muted small">Norasmiy fan-loyiha · nteuzb jamoasi. O‘yin materiallari Hotta Studio va Perfect World Games’ga tegishli.</p>
    </div>
  );
}
