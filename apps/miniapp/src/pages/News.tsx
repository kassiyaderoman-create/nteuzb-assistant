import { api } from "../api";
import type { Route } from "../router";
import { useQuery } from "../query";
import { formatDay } from "../format";
import { Chips, Empty, ErrorState, External, FavButton, Img, Link, PageHeader, Pager, SearchBox, Skeleton, useParamsState } from "../components/ui";

const CATEGORIES = [{id: "", label: "Barchasi"}, {id: "update", label: "Yangilanish"}, {id: "event", label: "Tadbir"},
  {id: "announcement", label: "E’lon"}, {id: "maintenance", label: "Tanaffus"}, {id: "community", label: "Jamoa"}];

export function NewsList({route}: { route: Route }) {
  const params = useParamsState("/news", route.query);
  const q = params.get("q"), category = params.get("category"), sort = params.get("sort") || "newest";
  const key = `news:${q}:${category}:${sort}:${params.page}`;
  const news = useQuery(key, () => api.news({q, category, page: params.page, per_page: 12, sort: sort === "oldest" ? "oldest" : undefined}));
  return (
    <div className="stack">
      <PageHeader title="Yangiliklar" subtitle="Rasmiy e’lonlar va jamoa xabarlari" />
      <SearchBox value={q} onChange={value => params.set({q: value})} placeholder="Yangiliklardan qidirish" />
      <Chips label="Turkum" options={CATEGORIES} value={category} onChange={id => params.set({category: id})} />
      <div className="row between">
        <span className="muted small">{news.data ? `${news.data.total} ta yangilik` : ""}</span>
        <button type="button" className="link-btn" onClick={() => params.set({sort: sort === "oldest" ? "" : "oldest"})}>
          {sort === "oldest" ? "Avval eskilari ↑" : "Avval yangilari ↓"}</button>
      </div>
      {news.loading ? <Skeleton rows={5} variant="card" /> : news.error ? <ErrorState error={news.error} retry={news.refetch} />
        : !news.data?.items.length ? <Empty title="Hech narsa topilmadi" text="Boshqa so‘z yoki turkumni sinab ko‘ring." /> : (
          <>
            {news.data.items.map(item => (
              <Link key={item.id} to={"/news/" + item.id} className="news-card">
                <Img src={item.image} className="news-img" />
                <div className="news-body">
                  <p className="meta"><span className="pill">{item.category_label}</span>{item.is_official ? <span className="pill ok">Rasmiy</span> : null}</p>
                  <h3>{item.title}</h3>
                  {item.description ? <p className="muted clamp">{item.description}</p> : null}
                  <p className="muted small">{formatDay(item.date)}</p>
                </div>
              </Link>
            ))}
            <Pager page={news.data.page} pages={news.data.pages} onPage={page => params.set({page})} />
          </>)}
    </div>
  );
}

export function NewsDetail({id}: { id: string }) {
  const item = useQuery("news:item:" + id, () => api.newsItem(id));
  if (item.loading) return <Skeleton rows={1} variant="card" />;
  if (item.error || !item.data) return <ErrorState error={item.error} retry={item.refetch} />;
  const news = item.data;
  return (
    <article className="stack detail">
      <Img src={news.image} className="detail-img" />
      <p className="meta"><span className="pill">{news.category_label}</span>{news.is_official ? <span className="pill ok">Rasmiy manba</span> : null}
        <span className="muted small">{formatDay(news.date)}</span></p>
      <h1>{news.title}</h1>
      {news.description ? <p className="lead">{news.description}</p> : null}
      <div className="actions">
        <External url={news.url} className="btn primary">To‘liq o‘qish ↗</External>
        <FavButton type="news" id={news.id} title={news.title} />
      </div>
      <p className="muted small">Manba: {news.source_label}. Maqola to‘liq holda manba saytida ochiladi.</p>
    </article>
  );
}
