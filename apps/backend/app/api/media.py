"""Share-card images for Telegram: /api/v1/media/{character|arc}/{id}.jpg

Character art on the site is mostly wide splash banners with the character standing right of centre and big
lettering on the left. Telegram shows such a picture small and the character gets lost, so this endpoint crops
the character into a portrait card (JPEG, which Telegram accepts by URL for photos). Only images of known catalog
items on the site's own host are fetched — never an arbitrary URL.
"""

from __future__ import annotations

import io
import time
from urllib.parse import urlsplit

import anyio
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from ..web import ApiError, rate_limit, state

CHARACTER_SIZE = (600, 800)
ARC_SIZE = (640, 640)
ARC_CARD_HEIGHT = 1000
BACKGROUND = (11, 15, 23)
MAX_BYTES = 8 * 1024 * 1024
CACHE_SECONDS = 24 * 3600
MEDIA_VERSION = 3  # bump when the pictures behind a card change, so cached cards are rebuilt
FALLBACK_CACHE_SECONDS = 600  # a fallback picture (the card was not reachable) is retried soon
# The site repository is public; while a site deploy is pending, its committed arc cards are read from GitHub.
SITE_REPO_RAW = "https://raw.githubusercontent.com/kassiyaderoman-create/nteuzb/main/dist"
_cache: dict[str, tuple[float, bytes]] = {}


def render_card(data: bytes, kind: str) -> bytes:
    """Wide art: crop a portrait slice around the character (right of centre); then fit onto a dark canvas."""
    from PIL import Image  # imported lazily: only this endpoint needs Pillow

    Image.MAX_IMAGE_PIXELS = 40_000_000
    with Image.open(io.BytesIO(data)) as source:
        source.load()
        image = source.convert("RGBA")
    width, height = image.size
    if kind == "arc_card":  # tall arc card art: keep its own shape, on the dark background
        scale = ARC_CARD_HEIGHT / height
        image = image.resize((max(1, round(width * scale)), ARC_CARD_HEIGHT), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", image.size, BACKGROUND + (255,))
        canvas.alpha_composite(image)
        out = io.BytesIO()
        canvas.convert("RGB").save(out, "JPEG", quality=88, optimize=True, progressive=True)
        return out.getvalue()
    size = CHARACTER_SIZE if kind == "character" else ARC_SIZE
    target_ratio = size[0] / size[1]
    if width > height * 1.3:  # splash banner: same framing as the Mini App (object-position 88%)
        crop_width = min(width, int(height * target_ratio))
        left = int((width - crop_width) * 0.88)
        image = image.crop((left, 0, left + crop_width, height))
    scale = min(size[0] / image.width, size[1] / image.height)  # fit, enlarging small art too
    image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", size, BACKGROUND + (255,))
    canvas.alpha_composite(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
    out = io.BytesIO()
    canvas.convert("RGB").save(out, "JPEG", quality=86, optimize=True, progressive=True)
    return out.getvalue()


async def card(request: Request) -> Response:
    rate_limit(request, "media", 120, 60)
    app = state(request)
    kind, item_id = request.path_params["kind"], request.path_params["id"]
    if kind not in ("character", "arc"):
        raise ApiError(404, "not_found", "Rasm topilmadi.")
    items = await (app.content.characters() if kind == "character" else app.content.arcs())
    item = next((entry for entry in items if entry["id"] == item_id), None)
    site = urlsplit(app.settings.site_url).netloc
    sources: list[tuple[str, str]] = []
    card_url = (item or {}).get("card_image") if kind == "arc" else None
    if card_url and urlsplit(card_url).netloc == site:
        sources.append((card_url, "arc_card"))
        path = urlsplit(card_url).path
        if path.startswith("/assets/arcs/cards/"):
            sources.append((SITE_REPO_RAW + path, "arc_card"))
    image_url = (item or {}).get("image")
    if image_url and urlsplit(image_url).netloc == site and urlsplit(image_url).scheme in ("https", "http"):
        sources.append((image_url, kind))
    if not sources:
        raise ApiError(404, "not_found", "Rasm topilmadi.")
    key = f"{MEDIA_VERSION}:{kind}:{item_id}:{sources[0][0]}"
    cached = _cache.get(key)
    if cached and time.monotonic() < cached[0]:
        body = cached[1]
    else:
        body, used = None, None
        for url, mode in sources:  # the arc card first; the icon if the card is missing
            try:
                response = await app.content.http.request("GET", url, timeout=15.0)
            except Exception:  # noqa: BLE001 - try the next source
                continue
            if response.status != 200 or not response.body or len(response.body) > MAX_BYTES:
                continue
            try:
                body = await anyio.to_thread.run_sync(render_card, response.body, mode)
                used = mode
                break
            except Exception:  # noqa: BLE001 - a broken image must not become a 500
                continue
        if body is None:
            raise ApiError(502, "image_unavailable", "Rasmni yuklab bo‘lmadi.")
        if len(_cache) > 300:
            _cache.clear()
        lifetime = CACHE_SECONDS if used == sources[0][1] else FALLBACK_CACHE_SECONDS
        _cache[key] = (time.monotonic() + lifetime, body)
    return Response(body, media_type="image/jpeg", headers={"cache-control": "public, max-age=86400"})


routes = [Route("/api/v1/media/{kind:str}/{id:str}.jpg", card, methods=["GET"])]
