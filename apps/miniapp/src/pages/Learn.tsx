import { api } from "../api";
import type { Route } from "../router";
import { useQuery } from "../query";
import { Chips, Empty, ErrorState, External, FavButton, Img, Link, PageHeader, Pager, SearchBox, Skeleton, useParamsState } from "../components/ui";

const GUIDE_CATS = [{id: "", label: "Barchasi"}, {id: "beginner", label: "Boshlang‘ich"}, {id: "city", label: "Shahar hayoti"},
  {id: "mission", label: "Missiyalar"}];
const VIDEO_CATS = [{id: "", label: "Barchasi"}, {id: "beginner", label: "Boshlovchilar"}, {id: "official", label: "Rasmiy"},
  {id: "community", label: "Jamoa"}, {id: "mission", label: "Missiyalar"}];

export function Guides({route}: { route: Route }) {
  const params = useParamsState("/guides", route.query);
  const q = params.get("q"), category = params.get("category");
  const list = useQuery(`guides:${q}:${category}:${params.page}`, () => api.guides({q, category, page: params.page, per_page: 15}));
  return (
    <div className="stack">
      <PageHeader title="Qo‘llanmalar" subtitle="O‘zbekcha rasmli yo‘riqnomalar" action={<Link to="/videos" className="btn small">Videolar →</Link>} />
      <SearchBox value={q} onChange={value => params.set({q: value})} placeholder="Missiya yoki mavzu nomi" />
      <Chips label="Turkum" options={GUIDE_CATS} value={category} onChange={id => params.set({category: id})} />
      {list.loading ? <Skeleton rows={5} /> : list.error ? <ErrorState error={list.error} retry={list.refetch} />
        : !list.data?.items.length ? <Empty title="Qo‘llanma topilmadi" text="Missiya nomini inglizcha yozib ko‘ring." /> : (
          <>
            {list.data.items.map(item => (
              <Link key={item.id} to={"/guides/" + item.id} className="row-card with-thumb">
                <Img src={item.image} className="thumb" alt={item.image_alt ?? ""} />
                <div><p className="row-title">{item.title}</p>
                  <p className="muted small">{item.category_label}{item.step_count ? ` · ${item.step_count} qadam` : ""}</p></div>
              </Link>
            ))}
            <Pager page={list.data.page} pages={list.data.pages} onPage={page => params.set({page})} />
          </>)}
    </div>
  );
}

export function GuideDetail({id}: { id: string }) {
  const item = useQuery("guide:" + id, () => api.guide(id));
  if (item.loading) return <Skeleton rows={1} variant="card" />;
  if (item.error || !item.data) return <ErrorState error={item.error} retry={item.refetch} />;
  const guide = item.data;
  return (
    <article className="stack detail">
      <p className="meta"><span className="pill">{guide.category_label}</span></p>
      <h1>{guide.title}</h1>
      {guide.description ? <p className="lead">{guide.description}</p> : null}
      <div className="actions"><FavButton type="guide" id={guide.id} title={guide.title} /><External url={guide.page_url}>Saytda ochish ↗</External></div>
      <ol className="steps">
        {(guide.steps ?? []).map((step, index) => (
          <li key={index} className="step">
            {step.image ? <Img src={step.image} className="step-img" alt={step.image_alt ?? ""} /> : null}
            {step.title ? <h3>{step.title}</h3> : null}
            {step.text ? <p>{step.text}</p> : null}
          </li>
        ))}
      </ol>
      {!guide.steps?.length ? <Empty title="Qadamlar saytda" text="Bu qo‘llanmaning rasmli versiyasi saytda joylashgan." /> : null}
    </article>
  );
}

export function Videos({route}: { route: Route }) {
  const params = useParamsState("/videos", route.query);
  const q = params.get("q"), category = params.get("category");
  const list = useQuery(`videos:${q}:${category}:${params.page}`, () => api.videos({q, category, page: params.page, per_page: 12}));
  return (
    <div className="stack">
      <PageHeader title="Videoqo‘llanmalar" subtitle="O‘zbekcha videolar va missiya yechimlari" />
      <SearchBox value={q} onChange={value => params.set({q: value})} placeholder="Video nomi" />
      <Chips label="Turkum" options={VIDEO_CATS} value={category} onChange={id => params.set({category: id})} />
      {list.loading ? <Skeleton rows={4} variant="card" /> : list.error ? <ErrorState error={list.error} retry={list.refetch} />
        : !list.data?.items.length ? <Empty title="Video topilmadi" /> : (
          <>
            <div className="video-grid">
              {list.data.items.map(video => (
                <div key={video.id} className="video-card">
                  <External url={video.url} className="video-thumb"><Img src={video.thumbnail} alt="" /><span className="play" aria-hidden="true">▶</span>
                    <span className="sr-only">YouTube’da ko‘rish: {video.title}</span></External>
                  <div className="video-body"><span className="pill">{video.category_label}</span><p className="row-title">{video.title}</p>
                    {video.description ? <p className="muted small clamp">{video.description}</p> : null}
                    <FavButton type="video" id={video.youtube_id} title={video.title} compact /></div>
                </div>
              ))}
            </div>
            <Pager page={list.data.page} pages={list.data.pages} onPage={page => params.set({page})} />
          </>)}
    </div>
  );
}
