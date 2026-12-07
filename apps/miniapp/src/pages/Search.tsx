// One search box for every section: characters, Arcs, guides, news, promo codes and videos.
import type { ReactNode } from "react";
import { api } from "../api";
import type { Route } from "../router";
import { useQuery } from "../query";
import { formatDay } from "../format";
import { Empty, ErrorState, External, Img, Link, PageHeader, RankBadge, SearchBox, Skeleton, useParamsState } from "../components/ui";

function Group({title, count, more, children}: { title: string; count: number; more?: string; children?: ReactNode }) {
  if (!count) return null;
  return (
    <section>
      <div className="section-head">
        <h2>{title} <span className="muted small">({count})</span></h2>
        {more ? <Link to={more} className="more">Barchasi →</Link> : null}
      </div>
      {children}
    </section>
  );
}

export function Search({route}: { route: Route }) {
  const params = useParamsState("/search", route.query);
  const q = params.get("q");
  const ready = q.length >= 2;
  const result = useQuery(ready ? "search:" + q.toLowerCase() : null, () => api.search(q, 6));
  const data = result.data;
  const enc = encodeURIComponent(q);

  return (
    <div className="stack-lg">
      <PageHeader title="Qidiruv" subtitle="Personaj, Arc, qo‘llanma, yangilik yoki promokod" />
      <SearchBox value={q} onChange={value => params.set({q: value})} placeholder="Masalan: Adler, Umbrella, missiya" autoFocus />
      {!ready ? <Empty title="Nima qidiramiz?" text="Kamida 2 ta harf yozing. Inglizcha nomlar ham ishlaydi." />
        : result.loading && !data ? <Skeleton rows={5} />
        : result.error ? <ErrorState error={result.error} retry={result.refetch} />
        : data && data.total === 0 ? <Empty title={`«${q}» bo‘yicha hech narsa topilmadi`} text="Nomning boshqacha yozilishini sinab ko‘ring." />
        : data ? (
          <>
            <Group title="Promokodlar" count={data.counts.promocodes} more="/promos">
              {data.results.promocodes.map(item => (
                <Link key={item.id} to="/promos" className="row-card code-row">
                  <code>{item.code}</code>
                  <span className="muted small">{item.status === "active" ? (item.expiry ? formatDay(item.expiry) + " gacha" : "Faol") : "Muddati o‘tgan"}</span>
                </Link>
              ))}
            </Group>
            <Group title="Personajlar" count={data.counts.characters} more={"/characters?q=" + enc}>
              <div className="grid">
                {data.results.characters.map(item => (
                  <Link key={item.id} to={"/characters/" + item.id} className="tile">
                    <Img src={item.image} className="tile-img" /><RankBadge rank={item.rank} />
                    <span className="tile-name">{item.name}</span><span className="tile-sub">{item.element ?? ""}</span>
                  </Link>
                ))}
              </div>
            </Group>
            <Group title="Arclar" count={data.counts.arcs} more={"/arcs?q=" + enc}>
              {data.results.arcs.map(item => (
                <Link key={item.id} to={"/arcs/" + item.id} className="row-card">
                  <Img src={item.image} className="thumb square" />
                  <div className="grow"><p className="row-title">{item.name}</p>
                    <p className="muted small">{[item.rank ? item.rank + " daraja" : "", item.arc_type ?? ""].filter(Boolean).join(" · ")}</p></div>
                  <span aria-hidden="true">›</span>
                </Link>
              ))}
            </Group>
            <Group title="Qo‘llanmalar" count={data.counts.guides} more={"/guides?q=" + enc}>
              {data.results.guides.map(item => (
                <Link key={item.id} to={"/guides/" + item.id} className="row-card">
                  <div className="grow"><p className="row-title">{item.title}</p><p className="muted small">{item.category_label}</p></div>
                  <span aria-hidden="true">›</span>
                </Link>
              ))}
            </Group>
            <Group title="Yangiliklar" count={data.counts.news} more={"/news?q=" + enc}>
              {data.results.news.map(item => (
                <Link key={item.id} to={"/news/" + item.id} className="row-card">
                  <div className="grow"><p className="row-title">{item.title}</p>
                    <p className="muted small">{item.category_label} · {formatDay(item.date)}</p></div>
                  <span aria-hidden="true">›</span>
                </Link>
              ))}
            </Group>
            <Group title="Videolar" count={data.counts.videos} more={"/videos?q=" + enc}>
              {data.results.videos.map(item => (
                <External key={item.id} url={item.url} className="row-card">
                  <Img src={item.thumbnail} className="thumb" />
                  <div className="grow"><p className="row-title">{item.title}</p><p className="muted small">{item.category_label}</p></div>
                </External>
              ))}
            </Group>
          </>
        ) : null}
    </div>
  );
}
