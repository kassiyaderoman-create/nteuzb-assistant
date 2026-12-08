"""Public /api/v1 content endpoints against the real website worker."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest

from .conftest import site_write

pytestmark = pytest.mark.anyio


async def test_health_and_openapi(client) -> None:  # noqa: ANN001
    response = await client.get("/api/v1/health")
    assert response.status == 200 and response.json()["database"] == "ok"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "x-request-id" in response.headers
    document = (await client.get("/api/v1/openapi.json")).json()
    assert "/api/v1/users/me/favorites" in document["paths"]
    assert document["paths"]["/api/v1/admin/users"]["get"]["security"] == [{"adminCookie": [], "csrf": []}]


async def test_news_list_filters_and_detail(client) -> None:  # noqa: ANN001
    body = (await client.get("/api/v1/news", params={"per_page": 5})).json()
    assert body["total"] >= 17 and len(body["items"]) == 5 and body["pages"] >= 4
    dates = [item["date"] for item in body["items"]]
    assert dates == sorted(dates, reverse=True)
    first = body["items"][0]
    assert first["url"].startswith(("https://", "http://127.0.0.1"))
    updates = (await client.get("/api/v1/news", params={"category": "update"})).json()["items"]
    assert updates and all(item["category"] == "update" for item in updates)
    found = (await client.get("/api/v1/news", params={"q": "elyms"})).json()["items"]
    assert any("Elyms" in item["title"] or "Elyms" in item["description"] for item in found)
    detail = await client.get(f"/api/v1/news/{first['id']}")
    assert detail.status == 200 and detail.json()["title"] == first["title"]
    assert (await client.get("/api/v1/news/doesnotexist")).status == 404


async def test_validation_errors_are_consistent(client) -> None:  # noqa: ANN001
    response = await client.get("/api/v1/news", params={"per_page": 1000})
    assert response.status == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert (await client.get("/api/v1/news", params={"category": "x"})).status == 422
    assert (await client.get("/api/v1/news", params={"q": "x" * 200})).status == 422
    missing = await client.get("/api/v1/nope")
    assert missing.status == 404 and missing.json()["error"]["code"] == "not_found"


async def test_promocode_statuses_never_invent_rewards(client, site_url) -> None:  # noqa: ANN001
    future = (date.today() + timedelta(days=30)).isoformat()
    past = (date.today() - timedelta(days=30)).isoformat()
    active, expired = "ACT" + uuid.uuid4().hex[:8].upper(), "OLD" + uuid.uuid4().hex[:8].upper()
    site_write(site_url, {"action": "save", "kind": "promos", "id": str(uuid.uuid4()), "mode": "create",
                          "fields": {"title": active, "url": "https://t.me/nteuzb/1", "expiry": future}})
    site_write(site_url, {"action": "save", "kind": "promos", "id": str(uuid.uuid4()), "mode": "create",
                          "fields": {"title": expired, "url": "https://t.me/nteuzb/2", "expiry": past}})
    client.app.state.nteuzb.content._cache.clear()
    body = (await client.get("/api/v1/promocodes")).json()
    by_code = {item["code"]: item for item in body["items"]}
    assert by_code[active]["status"] == "active" and by_code[active]["expiry"] == future
    assert by_code[expired]["status"] == "expired"
    assert by_code[active]["reward"] is None and by_code[active]["origin"] == "admin"
    only_active = (await client.get("/api/v1/promocodes", params={"status": "active"})).json()["items"]
    assert all(item["status"] == "active" for item in only_active)


async def test_characters_list_detail_and_filters(client) -> None:  # noqa: ANN001
    body = (await client.get("/api/v1/characters", params={"per_page": 100})).json()
    names = {item["name"] for item in body["items"]}
    assert {"Adler", "Elyms", "Male Zero", "Female Zero"} <= names
    zero_ids = {item["id"] for item in body["items"] if "Zero" in item["name"]}
    assert zero_ids == {"zero", "zero-female"}, "shared catalog id is split by page slug"
    search = (await client.get("/api/v1/characters", params={"q": "adl"})).json()["items"]
    assert [item["id"] for item in search] == ["adler"]
    detail = (await client.get("/api/v1/characters/adler")).json()
    profile = detail["profile"]
    assert profile["subtitle"] == "Alois V." and profile["role"] == "Qalqon va himoya"
    assert profile["damage_type"] == "Incantation"
    assert any(pair["label"] == "Tavsiya etilgan Arc" and pair["value"] == "Umbrella" for pair in profile["build"])
    assert {"id": "arc_fork_yuren", "name": "Umbrella"} in detail["related_arcs"]
    assert detail["image"].endswith("/assets/characters/adler.webp")
    assert (await client.get("/api/v1/characters/../../etc")).status == 404


async def test_arcs_detail_links_back_to_characters(client) -> None:  # noqa: ANN001
    body = (await client.get("/api/v1/arcs", params={"rank": "S", "per_page": 100})).json()
    assert body["items"] and all(item["rank"] == "S" for item in body["items"])
    assert "Qattiq" in body["facets"]["types"]
    umbrella = (await client.get("/api/v1/arcs/arc_fork_yuren")).json()
    assert umbrella["name"] == "Umbrella" and umbrella["stats"]
    assert any(item["id"] == "adler" for item in umbrella["recommended_for"])


async def test_guides_videos_game_missions(client) -> None:  # noqa: ANN001
    guides = (await client.get("/api/v1/guides", params={"per_page": 100})).json()
    categories = {item["category"] for item in guides["items"]}
    assert {"beginner", "city", "mission"} <= categories
    mission = next(item for item in guides["items"] if item["category"] == "mission")
    detail = (await client.get(f"/api/v1/guides/{mission['id']}")).json()
    assert detail["steps"] and detail["steps"][0]["image"]
    videos = (await client.get("/api/v1/videos", params={"per_page": 100})).json()["items"]
    assert any(item["youtube_id"] == "npFfF2iNJMY" and item["category"] == "beginner" for item in videos)
    assert len({item["youtube_id"] for item in videos}) == len(videos), "no duplicate videos"
    game = (await client.get("/api/v1/game/version")).json()
    assert game["version"] == "1.5" and game["timezone"] == "Asia/Tashkent"
    missions = (await client.get("/api/v1/game/missions", params={"q": "aubury"})).json()
    assert missions["items"] and missions["items"][0]["source_url"].startswith("https://nte.th.gl/")


async def test_search_covers_every_section_and_validates(client) -> None:  # noqa: ANN001
    body = (await client.get("/api/v1/search", params={"q": "adl"})).json()
    assert body["query"] == "adl"
    assert set(body["results"]) == {"characters", "arcs", "guides", "news", "promocodes", "videos"}
    assert [item["id"] for item in body["results"]["characters"]] == ["adler"]
    assert body["counts"]["characters"] == 1 and body["total"] >= 1
    assert all("steps" not in guide for guide in body["results"]["guides"])
    umbrella = (await client.get("/api/v1/search", params={"q": "umbrella", "limit": 1})).json()
    assert umbrella["results"]["arcs"][0]["id"] == "arc_fork_yuren"
    assert all(len(items) <= 1 for items in umbrella["results"].values())
    short = await client.get("/api/v1/search", params={"q": "a"})
    assert short.status == 400 and short.json()["error"]["code"] == "query_too_short"
    nothing = (await client.get("/api/v1/search", params={"q": "zzqqxx"})).json()
    assert nothing["total"] == 0


async def test_share_card_images_crop_wide_art_and_reject_unknown_items(client) -> None:  # noqa: ANN001
    import io

    from PIL import Image
    response = await client.get("/api/v1/media/character/adler.jpg")
    assert response.status == 200 and response.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(response.body)) as image:
        assert image.size == (600, 800)
    wide = Image.new("RGB", (970, 546), (0, 0, 0))
    wide.paste((255, 0, 0), (650, 0, 850, 546))  # the "character" stands right of centre
    buffer = io.BytesIO()
    wide.save(buffer, "PNG")
    from apps.backend.app.api.media import render_card
    with Image.open(io.BytesIO(render_card(buffer.getvalue(), "character"))) as card:
        assert card.size == (600, 800) and card.getpixel((300, 400))[0] > 200, "crop keeps the character in the middle"
    tall = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    tall.paste((0, 200, 0, 255), (300, 0, 740, 1024))
    buffer = io.BytesIO()
    tall.crop((300, 0, 740, 1024)).save(buffer, "PNG")
    with Image.open(io.BytesIO(render_card(buffer.getvalue(), "arc_card"))) as card:
        assert card.size == (430, 1000) and card.getpixel((215, 500))[1] > 180, "arc card keeps its tall shape"
    arc = (await client.get("/api/v1/search", params={"q": "umbrella", "limit": 1})).json()["results"]["arcs"][0]
    if arc.get("image", "").endswith(".webp") and "/assets/arcs/" in arc["image"]:
        assert arc["card_image"].endswith(arc["image"].rsplit("/", 1)[1]) and "/assets/arcs/cards/" in arc["card_image"]
    arc_card = await client.get(f"/api/v1/media/arc/{arc['id']}.jpg")
    assert arc_card.status == 200 and arc_card.headers["content-type"] == "image/jpeg"
    assert (await client.get("/api/v1/media/character/nobody.jpg")).status == 404
    assert (await client.get("/api/v1/media/user/adler.jpg")).status == 404
