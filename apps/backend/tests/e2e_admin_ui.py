"""Browser end-to-end check of the admin panel (manual: needs Playwright + Chromium).

    python -m apps.backend.tests.e2e_admin_ui http://127.0.0.1:8000 <admin-password>

Logs in with the shared password, opens every section, creates and deletes a
promo code through the website, creates and previews a broadcast, and fails on
any browser console error or CSP violation.
"""

from __future__ import annotations

import sys
import uuid

from playwright.sync_api import sync_playwright


def main(base: str, password: str, screenshots: str | None = None) -> None:
    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base + "/admin-panel/")
        page.fill("input[name=password]", "wrong-password-123456789")
        page.click("button[type=submit]")
        page.wait_for_selector(".notice.error")
        page.fill("input[name=password]", password)
        page.click("button[type=submit]")
        page.wait_for_selector("text=Jami foydalanuvchi")
        if screenshots:
            page.screenshot(path=f"{screenshots}/admin-dashboard.png", full_page=True)
        for label in ("Analitika", "Foydalanuvchilar", "Fikr-mulohazalar", "Sinxronizatsiya", "Audit jurnali", "Adminlar"):
            page.click(f"aside button:has-text('{label}')")
            page.wait_for_selector(f"main h1")
            page.wait_for_timeout(300)
            assert not page.query_selector(".notice.error"), f"{label}: {page.inner_text('.notice.error')}"
        # Content: create, verify, delete (confirm dialog)
        code = "E2E" + uuid.uuid4().hex[:6].upper()
        page.click("aside button:has-text('Kontent')")
        page.wait_for_selector("text=Yangi yozuv")
        page.fill("form input[name=title]", code)
        page.fill("form input[name=url]", "https://t.me/nteuzb/1")
        page.click("form button:has-text('Qo‘shish')")
        page.wait_for_selector("text=Saqlandi")
        page.click(f"summary:has-text('{code}')")
        page.click("details[open] button:has-text('O‘chirish')")
        page.click("#confirm-ok")
        page.wait_for_selector("text=O‘chirildi")
        # Broadcast: draft + preview (not confirmed, so nothing is sent)
        page.click("aside button:has-text('Xabar tarqatish')")
        page.wait_for_selector("text=Qoralama yaratish")
        page.fill("form input[required]", "E2E sinov <b>xabari</b>")
        page.click("button:has-text('Qoralama yaratish')")
        page.wait_for_selector("text=Telegram ko‘rinishi")
        assert "&lt;b&gt;xabari&lt;/b&gt;" in page.inner_text(".preview")
        if screenshots:
            page.screenshot(path=f"{screenshots}/admin-broadcast.png", full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        page.click("aside button:has-text('Boshqaruv paneli')")
        page.wait_for_selector("text=Jami foydalanuvchi")
        if screenshots:
            page.screenshot(path=f"{screenshots}/admin-mobile.png", full_page=True)
        page.click("button:has-text('Chiqish')")
        page.wait_for_selector("input[name=password]")
        browser.close()
    real_errors = [e for e in errors if "401" not in e]  # the wrong-password attempt logs one expected 401
    assert not real_errors, real_errors
    print("admin UI e2e: OK")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
