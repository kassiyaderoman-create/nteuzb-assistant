"""Content adapter: the website (Netlify Blobs + curated files) is the source of truth.

Reads the worker's /api/content/v1/*.json views and a few public HTML pages,
normalises them into stable API shapes, caches them briefly and keeps the last
good copy when the website cannot be reached. Never invents missing fields.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

import anyio

from shared.http import AsyncHttp, HttpError
from . import parsers

log = logging.getLogger("nteuzb.content")
TASHKENT = timezone(timedelta(hours=5))

NEWS_CATEGORIES = {
    "Yangilanish": "update", "Tadbir": "event", "Texnik tanaffus": "maintenance",
    "E’lon": "announcement", "Jamoa": "community",
}
NEWS_CATEGORY_LABELS = {value: key for key, value in NEWS_CATEGORIES.items()}
OFFICIAL_HOSTS = ("https://nte.perfectworld.com/", "https://store.steampowered.com/news/app/4508340/")


class ContentUnavailable(Exception):
    """The website could not be read and there is no earlier copy."""


@dataclass
class _Entry:
    value: Any
    fetched_at: float
    ok: bool


def tashkent_today() -> str:
    return datetime.now(TASHKENT).strftime("%Y-%m-%d")


def normalize_search(text: str) -> str:
    """Same folding as the website search (apostrophes, accents, punctuation)."""
    text = re.sub(r"[‘’ʻʼ']", "", text.lower())
    text = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    return re.sub(r"[^\w]+", " ", text).replace("_", " ").strip()


def matches(query: str, *values: str | None) -> bool:
    words = normalize_search(query).split()
    haystack = normalize_search(" ".join(v for v in values if v))
    return all(word in haystack for word in words)


def slugify(text: str) -> str:
    return re.sub(r"-+", "-", normalize_search(text).replace(" ", "-")).strip("-")[:80] or "item"


def short_hash(text: str, size: int = 12) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:size]


class ContentService:
    TTL = {"news": 120, "promocodes": 60, "videos": 300, "missions": 900, "characters": 600, "arcs": 600,
           "game": 300, "guides": 1800, "featured": 1800, "page": 1800}

    def __init__(self, site_url: str, http: AsyncHttp | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.site_url = site_url.rstrip("/")
        self.http = http or AsyncHttp(timeout=10.0)
        self.clock = clock
        self._cache: dict[str, _Entry] = {}
        self._locks: dict[str, anyio.Lock] = {}
        self.stale_keys: set[str] = set()

    def invalidate(self, *keys: str) -> None:
        """Forget cached copies so the next read fetches fresh data (after an admin write)."""
        for key in keys:
            self._cache.pop(key, None)

    # -- fetching ------------------------------------------------------------
    async def _cached(self, key: str, ttl: int, load: Callable[[], Awaitable[Any]]) -> Any:
        entry = self._cache.get(key)
        if entry and self.clock() - entry.fetched_at < ttl:
            return entry.value
        lock = self._locks.setdefault(key, anyio.Lock())
        async with lock:
            entry = self._cache.get(key)
            if entry and self.clock() - entry.fetched_at < ttl:
                return entry.value
            try:
                value = await load()
            except (HttpError, ValueError, KeyError, TypeError) as error:
                log.warning("Content source %s failed: %s", key, error)
                if entry is not None:  # last known good copy; retry after a short pause
                    entry.fetched_at = self.clock() - ttl + min(ttl, 30)
                    self.stale_keys.add(key)
                    return entry.value
                raise ContentUnavailable(key) from None
            self._cache[key] = _Entry(value, self.clock(), True)
            self.stale_keys.discard(key)
            return value

    async def _json(self, path: str) -> Any:
        response = await self.http.get(f"{self.site_url}/api/content/v1/{path}", headers={"accept": "application/json"})
        if response.status != 200:
            raise HttpError(f"content {path} returned {response.status}")
        return response.json()

    async def _html(self, path: str) -> str:
        if not re.fullmatch(r"/[a-z0-9-]+\.html", path):
            raise ValueError("unsafe page path")
        response = await self.http.get(f"{self.site_url}{path}", headers={"accept": "text/html"})
        if response.status != 200:
            raise HttpError(f"page {path} returned {response.status}")
        return response.text

    def absolute(self, url: str | None) -> str | None:
        if not url:
            return None
        if url.startswith("/") and not url.startswith("//"):
            return self.site_url + url
        return url if url.startswith("https://") else None

    # -- news ----------------------------------------------------------------
    async def news(self) -> list[dict[str, Any]]:
        async def load() -> list[dict[str, Any]]:
            items = []
            for raw in (await self._json("news.json"))["items"]:
                url = self.absolute(raw.get("url"))
                if not url or not raw.get("title") or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw.get("date", "")):
                    continue
                category = NEWS_CATEGORIES.get(raw.get("label", ""), "announcement")
                items.append({
                    "id": raw["id"], "title": raw["title"], "description": raw.get("description") or "",
                    "category": category, "category_label": raw.get("label") or NEWS_CATEGORY_LABELS[category],
                    "date": raw["date"], "url": url, "image": self.absolute(raw.get("image")),
                    "source_label": raw.get("source") or "Manbani ochish",
                    "is_official": url.startswith(OFFICIAL_HOSTS),
                })
            items.sort(key=lambda item: item["date"], reverse=True)
            return items
        return await self._cached("news", self.TTL["news"], load)

    # -- promo codes -----------------------------------------------------------
    async def promocodes(self) -> list[dict[str, Any]]:
        async def load() -> list[dict[str, Any]]:
            data = await self._json("promocodes.json")
            return [raw for raw in data["items"] if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", raw.get("code", ""))]
        raw_items = await self._cached("promocodes", self.TTL["promocodes"], load)
        today = tashkent_today()
        items = []
        for raw in raw_items:
            expiry = raw.get("expiry") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw.get("expiry") or "") else None
            # Codes come from the site admin or the team's #promokod Telegram format, both checked by the team.
            verified = raw.get("origin") in ("admin", "telegram")
            status = "expired" if expiry and expiry < today else "active" if verified else "unverified"
            items.append({
                "id": raw["id"], "code": raw["code"], "status": status, "expiry": expiry,
                "expiry_known": expiry is not None, "reward": None,  # no source publishes rewards; never guessed
                "source_url": self.absolute(raw.get("url")), "origin": raw.get("origin"),
                "origin_label": {"admin": "nteuzb jamoasi", "telegram": "@nteuzb Telegram kanali"}.get(raw.get("origin"), "Noma’lum"),
                "redeem_url": None, "added": raw.get("created"),
            })
        order = {"active": 0, "unverified": 1, "expired": 2}
        items.sort(key=lambda item: (order[item["status"]], item["expiry"] or "9999"))
        return items

    # -- catalog ---------------------------------------------------------------
    def _catalog_item(self, kind: str, raw: dict[str, Any]) -> dict[str, Any]:
        page = raw.get("url", "")
        curated = bool(raw.get("markup"))
        match = re.fullmatch(r"/personaj-([a-z0-9-]+)\.html", page)
        item_id = match.group(1) if match else raw["id"]
        facts = raw.get("facts") or {}
        item: dict[str, Any] = {
            "id": item_id, "catalog_id": raw["id"], "name": raw["title"],
            "rank": facts.get("rank"), "element": facts.get("element"),
            "page_url": self.absolute(page) if page else None, "source_url": raw.get("source"),
            "has_profile": bool(match), "curated": curated,
            "image": None, "icon": raw.get("icon"), "notes": raw.get("notes") or None,
            "facts": {k: v for k, v in facts.items() if k in ("hp", "atk", "def", "critRate", "critDamage")} or None,
            "materials_url": facts.get("materialsUrl"),
        }
        if kind == "characters" and curated:
            card = parsers.parse_character_card(raw["markup"])
            item["image"] = self.absolute(card.get("image"))
            item["blurb"] = card.get("blurb")
        if kind == "arcs" and curated:
            arc = parsers.parse_arc_markup(raw["markup"])
            item["image"] = self.absolute(arc.get("image"))
            # large card art (scripts/update-arc-art.py on the site) sits next to the icon: arcs/N.webp -> arcs/cards/N.webp
            icon = item["image"] or ""
            item["card_image"] = re.sub(r"/assets/arcs/(\d+)\.webp$", r"/assets/arcs/cards/\1.webp", icon) \
                if re.search(r"/assets/arcs/\d+\.webp$", icon) else None
            item["rank"] = item["rank"] or arc.get("rank")
            item["arc_type"] = arc.get("type")
            item["stats"] = arc.get("stats")
            item["effects"] = arc.get("effects")
            item["stats_source"] = arc.get("source")
        return item

    async def _catalog(self, kind: str) -> list[dict[str, Any]]:
        async def load() -> list[dict[str, Any]]:
            data = await self._json(f"catalog/{kind}.json")
            return [self._catalog_item(kind, raw) for raw in data["items"]
                    if isinstance(raw.get("id"), str) and isinstance(raw.get("title"), str)]
        return await self._cached(kind, self.TTL[kind], load)

    async def characters(self) -> list[dict[str, Any]]:
        return await self._catalog("characters")

    async def arcs(self) -> list[dict[str, Any]]:
        return await self._catalog("arcs")

    async def character_profile(self, item: dict[str, Any]) -> dict[str, Any]:
        """Full Uzbek profile parsed from the character's existing website page."""
        if not item.get("has_profile"):
            return {}
        path = "/personaj-" + item["id"] + ".html"
        return await self._cached("page:" + path, self.TTL["page"], lambda: self._parse_page(path))

    async def _parse_page(self, path: str) -> dict[str, Any]:
        profile = parsers.parse_character_page(await self._html(path))
        if profile.get("image"):
            profile["image"] = self.absolute(profile["image"])
        return profile

    # -- guides and videos -----------------------------------------------------
    async def missions(self) -> dict[str, Any]:
        return await self._cached("missions", self.TTL["missions"], lambda: self._json("missions.json"))

    async def guides(self) -> list[dict[str, Any]]:
        async def load_site() -> list[dict[str, Any]]:
            return parsers.parse_guide_cards(await self._html("/qollanmalar.html"))
        site, missions = await self._cached("guides", self.TTL["guides"], load_site), await self.missions()
        items: list[dict[str, Any]] = []
        for raw in site:
            items.append({
                "id": "site-" + slugify(raw["title"]), "title": raw["title"], "description": raw.get("description") or "",
                "category": raw["category"], "category_label": raw["category_label"],
                "image": self.absolute(raw.get("image")), "image_alt": raw.get("image_alt"),
                "page_url": self.absolute(raw.get("page")),
                "steps": [{"title": None, "text": text, "image": None} for text in raw.get("steps") or []],
                "aliases": [],
            })
        for raw in missions.get("guides", []):
            steps = [{"title": s.get("title"), "text": s.get("text"), "image": self.absolute(s.get("image")),
                      "image_alt": s.get("alt")} for s in raw.get("steps", [])]
            items.append({
                "id": "mission-" + slugify(raw["title"]), "title": raw["title"],
                "description": steps[0]["title"] if steps else "", "category": "mission",
                "category_label": "Missiya yechimi", "image": steps[0]["image"] if steps else None,
                "image_alt": steps[0].get("image_alt") if steps else None,
                "page_url": self.absolute("/missiyalar.html?q=" + raw["title"]) if raw.get("title") else None,
                "steps": steps, "aliases": raw.get("aliases", []),
            })
        return items

    async def videos(self) -> list[dict[str, Any]]:
        async def load_featured() -> list[dict[str, Any]]:
            return parsers.parse_featured_videos(await self._html("/videolar.html"))
        featured = await self._cached("featured", self.TTL["featured"], load_featured)
        dynamic = await self._cached("videos", self.TTL["videos"], lambda: self._json("videos.json"))
        missions = await self.missions()
        items: list[dict[str, Any]] = []
        seen: set[str] = set()

        def add(raw: dict[str, Any], category: str, label: str, origin: str, image: str | None = None) -> None:
            video_id = parsers.youtube_id(raw.get("url"))
            if not video_id or video_id in seen:
                return
            seen.add(video_id)
            items.append({
                "id": "yt-" + video_id, "youtube_id": video_id, "title": raw.get("title") or "Video",
                "description": raw.get("description") or "", "url": f"https://www.youtube.com/watch?v={video_id}",
                "thumbnail": self.absolute(image) or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
                "category": category, "category_label": label, "origin": origin,
                "aliases": raw.get("aliases") or [], "added": raw.get("created"),
            })

        for index, raw in enumerate(featured):
            add(raw, "beginner" if index == 0 else "official", "Boshlovchilar uchun" if index == 0 else "Rasmiy", "site",
                raw.get("image"))
        for raw in dynamic.get("items", []):
            add(raw, "community", "Jamoa videolari", raw.get("origin", "admin"))
        for raw in missions.get("videos", []):
            add(raw, "mission", "Missiya videolari", "site", raw.get("image"))
        for raw in missions.get("community", []):
            add(raw, "mission", "Missiya videolari", "admin")
        return items

    # -- game --------------------------------------------------------------------
    async def game(self) -> dict[str, Any]:
        data = await self._cached("game", self.TTL["game"], lambda: self._json("game.json"))
        banners = [{**banner, "image": self.absolute(banner.get("image"))} for banner in data.get("banners", [])]
        return {"version": data.get("version"), "banners": banners}

    def health(self) -> dict[str, Any]:
        return {"cached": sorted(key for key in self._cache if not key.startswith("page:")),
                "stale": sorted(self.stale_keys)}

