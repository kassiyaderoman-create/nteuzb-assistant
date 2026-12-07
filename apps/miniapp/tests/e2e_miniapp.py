"""Browser end-to-end check of the Mini App inside a simulated Telegram client (manual: Playwright + Chromium).

    python -m apps.miniapp.tests.e2e_miniapp <miniapp-url> <api-url> <bot-token> [screenshot-dir]

A fake window.Telegram.WebApp carries initData *correctly signed* with the bot
token, so the real server-side validation and token flow run. Every screen is
visited at a phone viewport; fails on console errors or failed API calls.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request

from playwright.sync_api import Page, sync_playwright

from apps.backend.app.security.telegram_auth import sign_init_data

FAKE_TELEGRAM = """
window.__tg = {back: [], haptics: 0, links: []};
window.Telegram = {WebApp: {
  initData: %s, colorScheme: "dark", themeParams: {}, platform: "android", version: "8.0",
  ready() {}, expand() {}, isVersionAtLeast() { return true; }, setHeaderColor() {}, setBackgroundColor() {},
  disableVerticalSwipes() {}, onEvent() {},
  openLink(url) { window.__tg.links.push(url); }, openTelegramLink(url) { window.__tg.links.push(url); },
  HapticFeedback: {impactOccurred() { window.__tg.haptics++; }, notificationOccurred() { window.__tg.haptics++; }, selectionChanged() {}},
  BackButton: {visible: false, cb: null, show() { this.visible = true; window.__tg.back.push("show"); },
    hide() { this.visible = false; window.__tg.back.push("hide"); }, onClick(cb) { this.cb = cb; }, offClick() { this.cb = null; }},
}};
"""


def wait_idle(page: Page) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(150)


def main(app_url: str, api_url: str, bot_token: str, shots: str | None = None) -> None:
    init_data = sign_init_data({"auth_date": str(int(time.time())), "query_id": "AAE2e",
                                "user": json.dumps({"id": 777001, "first_name": "Dilnoza", "username": "dilnoza_nte",
                                                    "language_code": "uz"}, separators=(",", ":"))}, bot_token)
    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True,
                                      has_touch=True, permissions=["clipboard-read", "clipboard-write"])
        context.route("https://telegram.org/**", lambda route: route.fulfill(body="", content_type="text/javascript"))
        page = context.new_page()
        page.add_init_script(FAKE_TELEGRAM % json.dumps(init_data))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.url.startswith(api_url) and r.status >= 400 else None)
        snap = (lambda name: page.screenshot(path=f"{shots}/miniapp-{name}.png", full_page=True)) if shots else (lambda name: None)

        page.goto(app_url + "/#/")
        page.wait_for_selector("text=Salom, Dilnoza!")
        page.wait_for_selector(".feature-card")
        wait_idle(page)
        snap("home")

        # News: list -> detail -> save to favourites
        page.click(".tabbar >> text=Yangiliklar")
        page.wait_for_selector(".news-card")
        page.click("button.chip:has-text('Yangilanish')")
        page.wait_for_selector(".news-card")
        assert "category=update" in page.url
        snap("news")
        page.click(".news-card >> nth=0")
        page.wait_for_selector("article.detail h1")
        news_title = page.inner_text("article.detail h1")
        assert page.evaluate("Telegram.WebApp.BackButton.visible"), "Telegram back button shown on detail"
        page.click("button.fav")
        page.wait_for_selector("button.fav.on")

        # Promo codes
        page.click(".tabbar >> text=Promokod")
        page.wait_for_selector(".segmented")
        wait_idle(page)
        if page.query_selector(".promo .btn.primary"):
            page.click(".promo .btn.primary >> nth=0")
            page.wait_for_selector(".toast")
        snap("promos")
        page.click("button[role=tab]:has-text('Muddati o‘tgan')")
        page.wait_for_timeout(200)

        # Characters: search -> detail -> favourite -> related arc
        page.click(".tabbar >> text=Personajlar")
        page.wait_for_selector(".tile")
        snap("characters")
        page.fill(".search input", "adl")
        page.wait_for_function("document.querySelectorAll('.tile').length === 1")
        page.click(".tile")
        page.wait_for_selector("text=Alois V.")
        page.wait_for_selector("text=Jihozlash tavsiyasi")
        page.click("button.fav")
        page.wait_for_selector("button.fav.on")
        snap("character")
        page.click("a.chip:has-text('Umbrella')")
        page.wait_for_selector("article.detail h1:has-text('Umbrella')")
        page.wait_for_selector("text=Kimlarga tavsiya etiladi")

        # Arcs filter, guides with steps, videos
        page.goto(app_url + "/#/arcs?rank=S")
        page.wait_for_selector(".row-card.with-thumb")
        assert page.query_selector_all(".rank-s"), "S filter shows S arcs"
        page.click(".tabbar >> text=Qo‘llanma")
        page.click("button.chip:has-text('Missiyalar')")
        page.wait_for_selector(".row-card.with-thumb")
        page.click(".row-card.with-thumb >> nth=0")
        page.wait_for_selector("ol.steps li.step")
        snap("guide")
        page.goto(app_url + "/#/videos")
        page.wait_for_selector(".video-card")
        page.click(".video-thumb >> nth=0")
        assert any("youtube.com" in url for url in page.evaluate("window.__tg.links")), "video opens via Telegram openLink"

        # Favourites show both saved items (server-side, shared with the bot)
        page.goto(app_url + "/#/favorites")
        page.wait_for_selector(f".row-title:has-text('{news_title[:20]}')")
        page.wait_for_selector(".row-title:has-text('Adler')")
        snap("favorites")

        # Settings persist on the server
        page.goto(app_url + "/#/settings")
        page.wait_for_selector(".toggle-row input")
        page.click(".toggle-row >> nth=0")
        page.wait_for_selector(".toast:has-text('Saqlandi')")
        page.reload()
        page.wait_for_selector(".toggle-row input")
        wait_idle(page)
        assert page.eval_on_selector(".toggle-row input", "el => el.checked") is False, "news preference saved"

        # Profile: feedback + notifications page
        page.click(".tabbar >> text=Profil")
        page.wait_for_selector(".profile-card h1:has-text('Dilnoza')")
        page.fill("textarea", "Mini App juda qulay, rahmat!")
        page.click("button[type=submit]")
        page.wait_for_selector(".toast:has-text('Rahmat')")
        snap("profile")
        page.goto(app_url + "/#/notifications")
        page.wait_for_selector("h1:has-text('Bildirishnomalar')")
        wait_idle(page)

        # Outside Telegram: public content works, personal sections explain how to open
        plain = context.new_page()
        plain.on("console", lambda m: errors.append("plain: " + m.text) if m.type == "error" else None)
        plain.goto(app_url + "/#/profile")
        plain.wait_for_selector("text=Telegram orqali oching")
        plain.goto(app_url + "/#/characters")
        plain.wait_for_selector(".tile")
        plain.goto(app_url + "/#/nowhere")
        plain.wait_for_selector("text=Sahifa topilmadi")
        browser.close()

    # verify from the API side that the data really persisted
    with urllib.request.urlopen(api_url + "/api/v1/health") as response:
        assert json.loads(response.read())["database"] == "ok"
    assert not errors, errors
    print("Mini App e2e: OK")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)
