import { api, mediaUrl } from "../api";
import type { Route } from "../router";
import { useQuery } from "../query";
import { Chips, Empty, ErrorState, External, FavButton, Img, Link, PageHeader, Pager, RankBadge, SearchBox, Skeleton,
  useParamsState } from "../components/ui";
import type { Pair } from "../types";

const RANKS = [{id: "", label: "Barchasi"}, {id: "S", label: "S daraja"}, {id: "A", label: "A daraja"}, {id: "B", label: "B daraja"}];

function Facts({pairs}: { pairs: Pair[] | null | undefined }) {
  if (!pairs?.length) return null;
  return <dl className="facts">{pairs.map(pair => <div key={pair.label}><dt>{pair.label}</dt><dd>{pair.value}</dd></div>)}</dl>;
}

export function Characters({route}: { route: Route }) {
  const params = useParamsState("/characters", route.query);
  const q = params.get("q"), rank = params.get("rank"), element = params.get("element");
  const list = useQuery(`characters:${q}:${rank}:${element}:${params.page}`,
    () => api.characters({q, rank, element, page: params.page, per_page: 30}));
  const elements = list.data?.facets.elements ?? [];
  return (
    <div className="stack">
      <PageHeader title="Personajlar" subtitle="O‘zbekcha profillar va jihozlash tavsiyalari"
        action={<Link to="/arcs" className="btn small">Arclar →</Link>} />
      <SearchBox value={q} onChange={value => params.set({q: value})} placeholder="Personaj nomi" />
      {list.data?.facets.ranks.length ? <Chips label="Daraja" options={RANKS.filter(r => !r.id || list.data?.facets.ranks.includes(r.id))}
        value={rank} onChange={id => params.set({rank: id})} /> : null}
      {elements.length ? <Chips label="Element" options={[{id: "", label: "Har qanday element"}, ...elements.map(e => ({id: e, label: e}))]}
        value={element} onChange={id => params.set({element: id})} /> : null}
      {list.loading ? <Skeleton rows={6} variant="grid" /> : list.error ? <ErrorState error={list.error} retry={list.refetch} />
        : !list.data?.items.length ? <Empty title="Personaj topilmadi" text="Nomning inglizcha yozilishini sinab ko‘ring." /> : (
          <>
            <div className="grid">
              {list.data.items.map(item => (
                <Link key={item.id} to={"/characters/" + item.id} className="tile">
                  <Img src={item.image} className="tile-img" /><RankBadge rank={item.rank} />
                  <span className="tile-name">{item.name}</span>
                  {item.element ? <span className="tile-sub">{item.element}</span> : item.has_profile ? <span className="tile-sub">O‘zbekcha profil</span> : null}
                </Link>
              ))}
            </div>
            <Pager page={list.data.page} pages={list.data.pages} onPage={page => params.set({page})} />
          </>)}
    </div>
  );
}

export function CharacterDetail({id}: { id: string }) {
  const item = useQuery("character:" + id, () => api.character(id));
  if (item.loading) return <Skeleton rows={1} variant="card" />;
  if (item.error || !item.data) return <ErrorState error={item.error} retry={item.refetch} />;
  const c = item.data, p = c.profile ?? {};
  const facts: Pair[] = [
    c.rank ? {label: "Daraja", value: c.rank} : null, c.element ? {label: "Element", value: c.element} : null,
    p.role ? {label: "Jangdagi roli", value: p.role} : null, p.damage_type ? {label: "Zarar turi", value: p.damage_type} : null,
    p.affiliation ? {label: "Joyi", value: p.affiliation} : null,
  ].filter((x): x is Pair => x !== null);
  return (
    <article className="stack detail">
      <div className="profile-hero">
        <Img src={c.image} className="profile-img" alt={c.name} />
        <div className="profile-head"><RankBadge rank={c.rank} /><h1>{c.name}</h1>{p.subtitle ? <p className="muted">{p.subtitle}</p> : null}
          <FavButton type="character" id={c.id} title={c.name} /></div>
      </div>
      <Facts pairs={facts} />
      {p.build?.length ? <section className="card"><h2>Jihozlash tavsiyasi</h2><Facts pairs={p.build} />
        {c.related_arcs.length ? <div className="chips">{c.related_arcs.map(arc =>
          <Link key={arc.id} to={"/arcs/" + arc.id} className="chip">⚔ {arc.name}</Link>)}</div> : null}
        <External url={p.build_source} className="link-btn">Jihozlash manbasi ↗</External></section> : null}
      {p.stats?.length ? <section className="card"><h2>1-darajadagi ko‘rsatkichlar</h2><Facts pairs={p.stats} /></section> : null}
      {c.facts ? <section className="card"><h2>Katalog ko‘rsatkichlari</h2>
        <Facts pairs={Object.entries(c.facts).map(([label, value]) => ({label: {hp: "Jon", atk: "Hujum", def: "Himoya", critRate: "Kritik ehtimol", critDamage: "Kritik zarar"}[label] ?? label, value}))} />
      </section> : null}
      {p.skills?.length ? <section className="card"><h2>Jangda nima qiladi?</h2>
        {p.skills.map(skill => <div key={skill.label} className="skill"><h3>{skill.label}</h3><p>{skill.value}</p></div>)}</section> : null}
      {p.story?.length ? <section className="card"><h2>Tarjimai hol</h2>
        {p.story.map(part => <div key={part.title}><h3>{part.title}</h3><p>{part.text}</p></div>)}</section> : null}
      {c.notes ? <section className="card"><h2>nteuzb izohlari</h2>
        {c.notes.role ? <p><b>Roli:</b> {c.notes.role}</p> : null}{c.notes.story ? <p>{c.notes.story}</p> : null}
        {c.notes.build ? <p>{c.notes.build}</p> : null}</section> : null}
      {c.related_guides.length ? <section><h2>Bog‘liq qo‘llanmalar</h2>{c.related_guides.map(guide =>
        <Link key={guide.id} to={"/guides/" + guide.id} className="row-card"><span className="row-title">{guide.title}</span><span aria-hidden="true">›</span></Link>)}</section> : null}
      {!c.has_profile && !c.facts ? <Empty title="O‘zbekcha profil hali tayyor emas" text="Batafsil ma’lumotni manba sahifasida ko‘ring." /> : null}
      <div className="actions">
        <External url={c.page_url}>Saytda ochish ↗</External>
        <External url={c.materials_url}>Materiallar hisoblagichi ↗</External>
        <External url={c.source_url}>Manba ↗</External>
      </div>
    </article>
  );
}

export function Arcs({route}: { route: Route }) {
  const params = useParamsState("/arcs", route.query);
  const q = params.get("q"), rank = params.get("rank"), type = params.get("type");
  const list = useQuery(`arcs:${q}:${rank}:${type}:${params.page}`, () => api.arcs({q, rank, type, page: params.page, per_page: 30}));
  return (
    <div className="stack">
      <PageHeader title="Arc katalogi" subtitle="Qurollar, ko‘rsatkichlar va passiv ta’sirlar"
        action={<Link to="/characters" className="btn small">Personajlar →</Link>} />
      <SearchBox value={q} onChange={value => params.set({q: value})} placeholder="Arc nomi" />
      <Chips label="Daraja" options={RANKS} value={rank} onChange={id => params.set({rank: id})} />
      {list.data?.facets.types.length ? <Chips label="Turi" options={[{id: "", label: "Har qanday tur"}, ...list.data.facets.types.map(t => ({id: t, label: t}))]}
        value={type} onChange={id => params.set({type: id})} /> : null}
      {list.loading ? <Skeleton rows={8} /> : list.error ? <ErrorState error={list.error} retry={list.refetch} />
        : !list.data?.items.length ? <Empty title="Arc topilmadi" /> : (
          <>
            {list.data.items.map(item => (
              <Link key={item.id} to={"/arcs/" + item.id} className="row-card with-thumb">
                <Img src={item.image} className="thumb square" />
                <div><p className="row-title">{item.name}</p><p className="muted small">{[item.rank && item.rank + " daraja", item.arc_type].filter(Boolean).join(" · ") || "Katalog yozuvi"}</p></div>
                <RankBadge rank={item.rank} />
              </Link>
            ))}
            <Pager page={list.data.page} pages={list.data.pages} onPage={page => params.set({page})} />
          </>)}
    </div>
  );
}

export function ArcDetail({id}: { id: string }) {
  const item = useQuery("arc:" + id, () => api.arc(id));
  if (item.loading) return <Skeleton rows={1} variant="card" />;
  if (item.error || !item.data) return <ErrorState error={item.error} retry={item.refetch} />;
  const arc = item.data;
  return (
    <article className="stack detail">
      <div className="profile-hero">
        {arc.card_image
          ? <Img src={mediaUrl("arc", arc.id)} fallback={arc.image} className="profile-img arc-card" alt={arc.name} />
          : <Img src={arc.image} className="profile-img square" alt={arc.name} />}
        <div className="profile-head"><RankBadge rank={arc.rank} /><h1>{arc.name}</h1>
          {arc.arc_type ? <p className="muted">{arc.arc_type}</p> : null}<FavButton type="arc" id={arc.id} title={arc.name} /></div>
      </div>
      {arc.stats?.length ? <section className="card"><h2>Ko‘rsatkichlar</h2><Facts pairs={arc.stats} /></section> : null}
      {arc.effects?.length ? <section className="card"><h2>Ta’siri</h2>{arc.effects.map(text => <p key={text}>{text}</p>)}</section> : null}
      {arc.notes ? <section className="card"><h2>nteuzb izohlari</h2>{Object.values(arc.notes).filter(Boolean).map(text => <p key={text}>{text}</p>)}</section> : null}
      {arc.recommended_for.length ? <section><h2>Kimlarga tavsiya etiladi</h2><div className="hscroll">
        {arc.recommended_for.map(c => <Link key={c.id} to={"/characters/" + c.id} className="portrait"><Img src={c.image} className="portrait-img" /><span>{c.name}</span></Link>)}
      </div></section> : null}
      {!arc.stats?.length && !arc.effects?.length ? <Empty title="Batafsil ko‘rsatkichlar manbada" /> : null}
      <div className="actions"><External url={arc.stats_source}>Ko‘rsatkichlar manbasi ↗</External><External url={arc.source_url}>Katalog ↗</External></div>
    </article>
  );
}
