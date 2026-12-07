"""Public, read-only content endpoints under /api/v1."""

from __future__ import annotations

from typing import Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from ..content.service import NEWS_CATEGORY_LABELS, matches
from ..web import ApiError, json_response, paginate, query_choice, query_text, rate_limit, state


def _public(request: Request) -> None:
    rate_limit(request, "public", 240, 60)


def _stale_header(request: Request, *keys: str) -> dict[str, str]:
    stale = state(request).content.stale_keys
    return {"x-content-stale": "1"} if any(key in stale for key in keys) else {}


async def health(request: Request) -> Response:
    app = state(request)
    db_ok = await app.db.ping()
    body = {"status": "ok" if db_ok else "degraded", "database": "ok" if db_ok else "unavailable",
            "content": app.content.health(), "environment": app.settings.environment,
            "uptime_seconds": int(__import__("time").time() - app.started_at), "version": "1.0.0"}
    return json_response(body, 200 if db_ok else 503, {"cache-control": "no-store"})


# --- news ------------------------------------------------------------------

async def list_news(request: Request) -> Response:
    _public(request)
    query = query_text(request, "q")
    category = query_choice(request, "category", set(NEWS_CATEGORY_LABELS))
    order = query_choice(request, "sort", {"newest", "oldest"}, "newest")
    official = query_choice(request, "official", {"true", "false"})
    items = await state(request).content.news()
    if category:
        items = [item for item in items if item["category"] == category]
    if official:
        items = [item for item in items if item["is_official"] == (official == "true")]
    if query:
        items = [item for item in items if matches(query, item["title"], item["description"])]
    if order == "oldest":
        items = list(reversed(items))
    body = paginate(items, request)
    body["categories"] = [{"id": key, "label": label} for key, label in NEWS_CATEGORY_LABELS.items()]
    return json_response(body, headers=_stale_header(request, "news"))


async def get_news(request: Request) -> Response:
    _public(request)
    news_id = request.path_params["id"]
    for item in await state(request).content.news():
        if item["id"] == news_id:
            return json_response(item, headers=_stale_header(request, "news"))
    raise ApiError(404, "not_found", "Yangilik topilmadi.")


# --- promo codes --------------------------------------------------------------

async def list_promocodes(request: Request) -> Response:
    _public(request)
    status = query_choice(request, "status", {"active", "expired", "unverified", "all"}, "all")
    items = await state(request).content.promocodes()
    if status != "all":
        items = [item for item in items if item["status"] == status]
    counts: dict[str, int] = {"active": 0, "expired": 0, "unverified": 0}
    for item in await state(request).content.promocodes():
        counts[item["status"]] += 1
    return json_response({"items": items, "counts": counts}, headers=_stale_header(request, "promocodes"))


# --- characters and arcs ------------------------------------------------------------

def _filter_catalog(request: Request, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    query = query_text(request, "q")
    rank = query_choice(request, "rank", {"S", "A", "B"})
    element = query_text(request, "element", 40)
    if query:
        items = [item for item in items if matches(query, item["name"], item.get("catalog_id"))]
    if rank:
        items = [item for item in items if item.get("rank") == rank]
    if element:
        items = [item for item in items if (item.get("element") or "").lower() == element.lower()]
    if query_choice(request, "sort", {"name", "default"}, "default") == "name":
        items = sorted(items, key=lambda item: item["name"].lower())
    return items


def _facets(items: list[dict[str, Any]]) -> dict[str, list[str]]:
    return {"ranks": sorted({item["rank"] for item in items if item.get("rank")}),
            "elements": sorted({item["element"] for item in items if item.get("element")})}


async def list_characters(request: Request) -> Response:
    _public(request)
    items = await state(request).content.characters()
    body = paginate(_filter_catalog(request, items), request, 30)
    body["facets"] = _facets(items)
    return json_response(body, headers=_stale_header(request, "characters"))


async def get_character(request: Request) -> Response:
    _public(request)
    content = state(request).content
    character_id = request.path_params["id"]
    item = next((entry for entry in await content.characters() if entry["id"] == character_id), None)
    if item is None:
        raise ApiError(404, "not_found", "Personaj topilmadi.")
    profile = await content.character_profile(item)
    related_guides = [{"id": guide["id"], "title": guide["title"]} for guide in await content.guides()
                      if matches(item["name"], guide["title"], " ".join(guide.get("aliases", [])),
                                 " ".join(step.get("text") or "" for step in guide.get("steps", [])))][:5]
    recommended_arcs = [pair["value"] for pair in profile.get("build", []) if "Arc" in pair["label"]]
    arcs = await content.arcs()
    arc_links = [{"id": arc["id"], "name": arc["name"]} for name in recommended_arcs
                 for arc in arcs if arc["name"].lower() == name.lower()]
    return json_response({**item, "image": profile.get("image") or item["image"], "profile": profile or None,
                          "related_guides": related_guides, "related_arcs": arc_links},
                         headers=_stale_header(request, "characters"))


async def list_arcs(request: Request) -> Response:
    _public(request)
    items = await state(request).content.arcs()
    arc_type = query_text(request, "type", 40)
    filtered = _filter_catalog(request, items)
    if arc_type:
        filtered = [item for item in filtered if (item.get("arc_type") or "").lower() == arc_type.lower()]
    body = paginate(filtered, request, 30)
    body["facets"] = {**_facets(items), "types": sorted({item["arc_type"] for item in items if item.get("arc_type")})}
    return json_response(body, headers=_stale_header(request, "arcs"))


async def get_arc(request: Request) -> Response:
    _public(request)
    content = state(request).content
    arc = next((entry for entry in await content.arcs() if entry["id"] == request.path_params["id"]), None)
    if arc is None:
        raise ApiError(404, "not_found", "Arc topilmadi.")
    users = []
    for character in await content.characters():
        if not character.get("has_profile"):
            continue
        profile = await content.character_profile(character)
        if any("Arc" in pair["label"] and pair["value"].lower() == arc["name"].lower() for pair in profile.get("build", [])):
            users.append({"id": character["id"], "name": character["name"], "image": character["image"]})
    return json_response({**arc, "recommended_for": users}, headers=_stale_header(request, "arcs"))


# --- guides, videos, game ------------------------------------------------------------

GUIDE_CATEGORIES = {"beginner", "city", "mission", "general"}


async def list_guides(request: Request) -> Response:
    _public(request)
    query = query_text(request, "q")
    category = query_choice(request, "category", GUIDE_CATEGORIES)
    items = await state(request).content.guides()
    if category:
        items = [item for item in items if item["category"] == category]
    if query:
        items = [item for item in items if matches(query, item["title"], item["description"], " ".join(item["aliases"]))]
    body = paginate([{k: v for k, v in item.items() if k != "steps"} | {"step_count": len(item["steps"])} for item in items],
                    request)
    body["categories"] = [{"id": "beginner", "label": "Boshlang‘ich"}, {"id": "city", "label": "Shahar hayoti"},
                          {"id": "mission", "label": "Missiya yechimi"}]
    return json_response(body)


async def get_guide(request: Request) -> Response:
    _public(request)
    guide = next((item for item in await state(request).content.guides() if item["id"] == request.path_params["id"]), None)
    if guide is None:
        raise ApiError(404, "not_found", "Qo‘llanma topilmadi.")
    return json_response(guide)


async def list_videos(request: Request) -> Response:
    _public(request)
    query = query_text(request, "q")
    category = query_choice(request, "category", {"beginner", "official", "community", "mission"})
    items = await state(request).content.videos()
    if category:
        items = [item for item in items if item["category"] == category]
    if query:
        items = [item for item in items if matches(query, item["title"], item["description"], " ".join(item["aliases"]))]
    return json_response(paginate(items, request, 30), headers=_stale_header(request, "videos"))


async def game_version(request: Request) -> Response:
    _public(request)
    game = await state(request).content.game()
    active = [banner for banner in game["banners"] if banner["status"] == "active"]
    return json_response({"version": game["version"], "active_banners": active, "banners": game["banners"],
                          "timezone": "Asia/Tashkent"}, headers=_stale_header(request, "game"))


async def game_missions(request: Request) -> Response:
    _public(request)
    query = query_text(request, "q")
    data = await state(request).content.missions()
    quests = [{"title": quest["title"], "source_url": quest["url"]} for quest in data.get("quests", [])
              if isinstance(quest.get("title"), str) and str(quest.get("url", "")).startswith("https://")]
    community = [{"title": item["title"], "video_url": item["url"], "description": item.get("description")}
                 for item in data.get("community", [])]
    if query:
        quests = [quest for quest in quests if matches(query, quest["title"])]
        community = [item for item in community if matches(query, item["title"], item.get("description"))]
    body = paginate(quests, request, 50)
    body["community_videos"] = community[:20]
    return json_response(body)


# --- search across every section ------------------------------------------------------

SEARCH_SECTIONS = ("characters", "arcs", "guides", "news", "promocodes", "videos")


async def search(request: Request) -> Response:
    """One query, every section: used by the Mini App search page and the bot's inline mode."""
    _public(request)
    query = query_text(request, "q")
    if len(query) < 2:
        raise ApiError(400, "query_too_short", "Qidirish uchun kamida 2 ta belgi yozing.")
    try:
        limit = max(1, min(int(request.query_params.get("limit", "5")), 10))
    except ValueError:
        limit = 5
    content = state(request).content
    characters = [item for item in await content.characters() if matches(query, item["name"], item.get("catalog_id"))]
    arcs = [item for item in await content.arcs() if matches(query, item["name"], item.get("catalog_id"))]
    guides = [{k: v for k, v in item.items() if k != "steps"} for item in await content.guides()
              if matches(query, item["title"], item["description"], " ".join(item["aliases"]))]
    news = [item for item in await content.news() if matches(query, item["title"], item["description"])]
    promocodes = [item for item in await content.promocodes() if matches(query, item["code"])]
    videos = [item for item in await content.videos()
              if matches(query, item["title"], item["description"], " ".join(item["aliases"]))]
    found = {"characters": characters, "arcs": arcs, "guides": guides, "news": news, "promocodes": promocodes,
             "videos": videos}
    return json_response({"query": query, "results": {key: found[key][:limit] for key in SEARCH_SECTIONS},
                          "counts": {key: len(found[key]) for key in SEARCH_SECTIONS},
                          "total": sum(len(items) for items in found.values())})


routes = [
    Route("/api/v1/health", health),
    Route("/api/v1/news", list_news),
    Route("/api/v1/news/{id:str}", get_news),
    Route("/api/v1/promocodes", list_promocodes),
    Route("/api/v1/characters", list_characters),
    Route("/api/v1/characters/{id:str}", get_character),
    Route("/api/v1/arcs", list_arcs),
    Route("/api/v1/arcs/{id:str}", get_arc),
    Route("/api/v1/guides", list_guides),
    Route("/api/v1/guides/{id:str}", get_guide),
    Route("/api/v1/videos", list_videos),
    Route("/api/v1/game/version", game_version),
    Route("/api/v1/game/missions", game_missions),
    Route("/api/v1/search", search),
]
