import { Component, useEffect } from "react";
import type { ReactNode } from "react";
import { isRoot, useRoute } from "./router";
import { setBackButton } from "./telegram";
import { api } from "./api";
import { ToastProvider } from "./components/ui";
import { Home } from "./pages/Home";
import { NewsDetail, NewsList } from "./pages/News";
import { Promos } from "./pages/Promos";
import { ArcDetail, Arcs, CharacterDetail, Characters } from "./pages/Catalog";
import { GuideDetail, Guides, Videos } from "./pages/Learn";
import { Favorites, Notifications, Profile, Settings } from "./pages/Account";
import { Search } from "./pages/Search";

const NAV = [
  ["/", "home", "Uy", "⌂"], ["/news", "news", "Yangiliklar", "✉"], ["/characters", "characters", "Personajlar", "☺"],
  ["/promos", "promos", "Promokod", "🎁"], ["/guides", "guides", "Qo‘llanma", "☰"], ["/profile", "profile", "Profil", "◉"],
] as const;
const SECTION_OF: Record<string, string> = {newsItem: "news", character: "characters", arc: "characters", arcs: "characters",
  guide: "guides", videos: "guides", favorites: "profile", notifications: "profile", settings: "profile"};

class Boundary extends Component<{ children?: ReactNode; resetKey: string }, { failed: boolean; key: string }> {
  constructor(props: { children?: ReactNode; resetKey: string }) { super(props); this.state = {failed: false, key: props.resetKey}; }
  static getDerivedStateFromError() { return {failed: true}; }
  static getDerivedStateFromProps(props: { resetKey: string }, state: { failed: boolean; key: string }) {
    return props.resetKey !== state.key ? {failed: false, key: props.resetKey} : null;
  }
  render() {
    if (this.state.failed) {
      return <div className="state error" role="alert"><p>Sahifani ko‘rsatib bo‘lmadi.</p>
        <a className="btn primary" href="#/">Bosh sahifa</a></div>;
    }
    return this.props.children;
  }
}

function Screen() {
  const route = useRoute();
  const id = route.params.id ?? "";
  switch (route.name) {
    case "home": return <Home />;
    case "news": return <NewsList route={route} />;
    case "newsItem": return <NewsDetail id={id} />;
    case "promos": return <Promos />;
    case "characters": return <Characters route={route} />;
    case "character": return <CharacterDetail id={id} />;
    case "arcs": return <Arcs route={route} />;
    case "arc": return <ArcDetail id={id} />;
    case "guides": return <Guides route={route} />;
    case "guide": return <GuideDetail id={id} />;
    case "videos": return <Videos route={route} />;
    case "favorites": return <Favorites />;
    case "notifications": return <Notifications />;
    case "profile": return <Profile />;
    case "settings": return <Settings />;
    case "search": return <Search route={route} />;
    default:
      return <div className="state"><p className="state-title">Sahifa topilmadi</p><a className="btn primary" href="#/">Bosh sahifa</a></div>;
  }
}

export function App() {
  const route = useRoute();
  useEffect(() => {
    setBackButton(!isRoot(route.name), () => (history.length > 1 ? history.back() : (location.hash = "#/")));
    window.scrollTo(0, 0);
    if (["news", "promos", "characters", "arcs", "guides", "videos", "favorites"].includes(route.name)) {
      api.event("open_section", route.name);
    }
  }, [route.name, route.path]);
  const section = SECTION_OF[route.name] ?? route.name;
  return (
    <ToastProvider>
      <main className="app" id="main">
        <Boundary resetKey={route.path}><Screen /></Boundary>
      </main>
      <nav className="tabbar" aria-label="Asosiy bo‘limlar">
        {NAV.map(([path, name, label, icon]) => (
          <a key={name} href={"#" + path} className="tab" aria-current={section === name ? "page" : undefined}>
            <span className="tab-icon" aria-hidden="true">{icon}</span><span className="tab-label">{label}</span>
          </a>
        ))}
      </nav>
    </ToastProvider>
  );
}
