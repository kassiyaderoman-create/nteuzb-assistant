"""Bot commands, menus and callbacks end to end: bot -> real API -> real website worker."""

from __future__ import annotations

import pytest

from apps.bot.handlers import COMMANDS, MENU, REPLY_KEYBOARD
from apps.bot.main import Dispatcher, create_webhook_app
from apps.bot.config import load_bot_settings
from apps.backend.app.config import ConfigError
from apps.backend.tests.asgi_client import AsgiClient
from .conftest import callback, inline, message

pytestmark = pytest.mark.anyio


async def test_start_registers_once_and_shows_full_menu(bot, telegram, app) -> None:  # noqa: ANN001
    await bot.handle_update(message("/start"))
    welcome = telegram.last("sendMessage")
    assert "Assalomu alaykum, <b>Dilnoza</b>" in welcome["text"]
    assert "keyboard" in welcome["reply_markup"], "welcome carries the persistent keyboard, no duplicate inline menu"
    await bot.handle_update(message("🏠 Menyu"))
    menu = telegram.last_screen()
    data = {b.get("callback_data") for b in telegram.buttons(menu)}
    assert {d for row in MENU for _, d in row} <= data
    assert telegram.buttons(menu)[0]["web_app"]["url"] == "https://miniapp.example"
    keyboard_data = {d for row in REPLY_KEYBOARD for _, d in row}
    assert not keyboard_data & {d for row in MENU for _, d in row}, "inline menu must not repeat the keyboard"
    await bot.handle_update(message("/start"))
    assert "Yana xush kelibsiz" in telegram.last("sendMessage")["text"]
    count = await app.state.nteuzb.db.run(lambda c: c.scalar("SELECT COUNT(*) AS n FROM users WHERE telegram_id = 9001"))
    assert count == 1


async def test_start_sends_persistent_reply_keyboard_and_buttons_work(bot, telegram) -> None:  # noqa: ANN001
    await bot.handle_update(message("/start"))
    keyboard_message = [c for c in telegram.calls if c[0] == "sendMessage" and "keyboard" in (c[1].get("reply_markup") or {})]
    assert keyboard_message, "reply keyboard was not sent"
    markup = keyboard_message[-1][1]["reply_markup"]
    assert markup["is_persistent"] and markup["resize_keyboard"]
    assert [[b["text"] for b in row] for row in markup["keyboard"]] == [[label for label, _ in row] for row in REPLY_KEYBOARD]
    for row in REPLY_KEYBOARD:
        for label, data in row:
            await bot.handle_update(message(label))
            sent = telegram.last("sendMessage")
            assert "Ma’lumotni hozir yuklab bo‘lmadi" not in sent.get("text", sent.get("caption", "")), label
            if data == "search":
                assert "Qidirish uchun" in sent["text"]
    await bot.handle_update(message("🧑‍🎤 Personajlar"))
    assert "Personajlar" in telegram.last_screen().get("text", "")


async def test_every_menu_button_answers(bot, telegram) -> None:  # noqa: ANN001
    await bot.handle_update(message("/start"))
    for row in MENU:
        for label, data in row:
            await bot.handle_update(callback(data))
            screen = telegram.last_screen()
            assert "Ma’lumotni hozir yuklab bo‘lmadi" not in screen["text" if "text" in screen else "caption"], label
            assert telegram.last("answerCallbackQuery")["callback_query_id"]


async def test_news_list_detail_paging_and_filters(bot, telegram) -> None:  # noqa: ANN001
    await bot.handle_update(callback("n:l:1"))
    screen = telegram.last_screen()
    assert screen["text"].startswith("📰 <b>Yangiliklar</b>")
    item_buttons = [b for b in telegram.buttons() if b.get("callback_data", "").startswith("n:i:")]
    assert len(item_buttons) == 5
    assert any(b.get("callback_data") == "n:l:2" for b in telegram.buttons())
    await bot.handle_update(callback(item_buttons[0]["callback_data"]))
    detail = telegram.last_screen()
    body = detail.get("text") or detail.get("caption")
    assert "📰 <b>" in body and any(b.get("url", "").startswith("https://") for b in telegram.buttons(detail))
    await bot.handle_update(callback("n:l:1:update"))
    assert "Yangilanish" in telegram.last_screen()["text"]


async def test_promocodes_copy_buttons_and_no_invented_rewards(bot, telegram, site_url) -> None:  # noqa: ANN001
    import uuid
    from apps.backend.tests.conftest import site_write

    code = "BOT" + uuid.uuid4().hex[:6].upper()
    site_write(site_url, {"action": "save", "kind": "promos", "id": str(uuid.uuid4()), "mode": "create",
                          "fields": {"title": code, "url": "https://t.me/nteuzb/3", "expiry": "2099-12-31"}})
    bot.api.http.client.app.state.nteuzb.content._cache.clear()
    await bot.handle_update(callback("p:l:active"))
    screen = telegram.last_screen()
    assert f"<code>{code}</code>" in screen["text"] and "Mukofot: manbada ko‘rsatilmagan" in screen["text"]
    copy = [b for b in telegram.buttons() if "copy_text" in b]
    assert {"text": code} in [b["copy_text"] for b in copy]
    await bot.handle_update(callback("p:l:expired"))
    assert "Muddati o‘tgan" in telegram.last_screen()["text"]


async def test_character_detail_photo_favorite_and_related(bot, telegram) -> None:  # noqa: ANN001
    await bot.handle_update(callback("c:l:1"))
    assert any(b.get("callback_data") == "c:i:adler" for b in telegram.buttons())
    await bot.handle_update(callback("c:i:adler"))
    screen = telegram.last_screen()
    caption = screen.get("caption") or screen.get("text")
    assert "<b>Adler</b> — Alois V." in caption and "Qalqon va himoya" in caption
    assert any(b.get("callback_data") == "a:i:arc_fork_yuren" for b in telegram.buttons(screen))
    await bot.handle_update(callback("f:character:adler"))
    assert telegram.last("answerCallbackQuery")["text"] == "⭐ Sevimlilarga qo‘shildi"
    assert any("Sevimlilardan olib tashlash" in b["text"] for b in telegram.buttons())
    await bot.handle_update(callback("fav"))
    assert any(b.get("callback_data") == "c:i:adler" for b in telegram.buttons())
    await bot.handle_update(callback("f:character:adler"))
    assert telegram.last("answerCallbackQuery")["text"] == "Sevimlilardan olib tashlandi"


async def test_arcs_guides_videos_game(bot, telegram) -> None:  # noqa: ANN001
    await bot.handle_update(callback("a:l:1:S"))
    assert "S daraja" in telegram.last_screen()["text"]
    await bot.handle_update(callback("a:i:arc_fork_yuren"))
    arc = telegram.last_screen()
    assert "Umbrella" in (arc.get("caption") or arc["text"])
    assert any(b.get("callback_data") == "c:i:adler" for b in telegram.buttons(arc))
    await bot.handle_update(callback("g:l:1:mission"))
    guide_button = next(b for b in telegram.buttons() if b.get("callback_data", "").startswith("g:i:"))
    await bot.handle_update(callback(guide_button["callback_data"]))
    assert "1. <b>" in telegram.last_screen()["text"]
    await bot.handle_update(callback("v:l:1"))
    video_button = next(b for b in telegram.buttons() if b.get("callback_data", "").startswith("v:i:"))
    await bot.handle_update(callback(video_button["callback_data"]))
    assert any(b.get("url", "").startswith("https://www.youtube.com/watch?v=") for b in telegram.buttons())
    await bot.handle_update(callback("game"))
    assert "Joriy versiya: <b>1.5</b>" in telegram.last_screen()["text"]


async def test_notification_settings_persist_and_sync_with_api(bot, telegram, app) -> None:  # noqa: ANN001
    await bot.handle_update(message("/settings"))
    assert "✅ Yangiliklar" in [b["text"] for b in telegram.buttons()]
    await bot.handle_update(callback("s:t:news"))
    assert telegram.last("answerCallbackQuery")["text"] == "Yangiliklar: o‘chirildi"
    assert "❌ Yangiliklar" in [b["text"] for b in telegram.buttons()]
    prefs = await app.state.nteuzb.db.run(lambda c: c.one(
        "SELECT p.news FROM notification_preferences p JOIN users u ON u.id = p.user_id WHERE u.telegram_id = 9001"))
    assert prefs["news"] == 0


async def test_feedback_flow_and_cancel(bot, telegram, app) -> None:  # noqa: ANN001
    await bot.handle_update(message("/feedback"))
    await bot.handle_update(message("abc"))
    assert "5 dan 2000" in telegram.last("sendMessage")["text"]
    await bot.handle_update(message("Adler sahifasida xato bor"))
    assert telegram.last("sendMessage")["text"].startswith("✅ Rahmat")
    stored = await app.state.nteuzb.db.run(lambda c: c.one("SELECT source, message FROM feedback ORDER BY id DESC LIMIT 1"))
    assert stored == {"source": "bot", "message": "Adler sahifasida xato bor"}
    await bot.handle_update(message("/feedback"))
    await bot.handle_update(message("/cancel"))
    await bot.handle_update(message("Adler"))
    assert "natijalar" in telegram.last("sendMessage")["text"], "after cancel, text is a search again"


async def test_search_and_unknown_input(bot, telegram) -> None:  # noqa: ANN001
    await bot.handle_update(message("umbrella"))
    assert any(b.get("callback_data") == "a:i:arc_fork_yuren" for b in telegram.buttons())
    await bot.handle_update(message("zzzzqqqq"))
    assert "hech narsa topilmadi" in telegram.last("sendMessage")["text"]
    await bot.handle_update(callback("q:characters"))
    await bot.handle_update(message("elyms"))
    assert any(b.get("callback_data") == "c:i:elyms" for b in telegram.buttons())
    await bot.handle_update(message("/unknowncmd"))
    assert "Bunday buyruq yo‘q" in telegram.last("sendMessage")["text"]
    await bot.handle_update(callback("x:y:z"))
    assert telegram.last("answerCallbackQuery")["text"] == "Bu tugma eskirgan. /menu ni bosing."
    await bot.handle_update(callback("c:i:does-not-exist"))
    assert "topilmadi" in telegram.last_screen()["text"]


async def test_html_in_user_names_is_escaped(bot, telegram) -> None:  # noqa: ANN001
    await bot.handle_update(message("/start", user_id=9100, first_name="<b>x</b>&"))
    assert "&lt;b&gt;x&lt;/b&gt;&amp;" in telegram.last("sendMessage")["text"]


async def test_blocked_users_and_backend_outage(bot, telegram, app) -> None:  # noqa: ANN001
    await bot.handle_update(message("/start", user_id=9200))
    await app.state.nteuzb.db.run(lambda c: c.execute("UPDATE users SET is_blocked = 1 WHERE telegram_id = 9200"))
    await bot.handle_update(message("/start", user_id=9200))
    assert "cheklangan" in telegram.last("sendMessage")["text"]
    telegram.blocked.add(9300)
    await bot.handle_update(message("/start", user_id=9300))  # 403 from Telegram -> user marked, no crash
    assert await app.state.nteuzb.db.run(lambda c: c.scalar("SELECT bot_blocked FROM users WHERE telegram_id = 9300")) == 1
    bot.api.secret = "wrong-secret"  # simulate API unavailable/misconfigured
    bot.known.clear()
    await bot.handle_update(message("/news", user_id=9400))
    assert "yuklab bo‘lmadi" in telegram.last("sendMessage")["text"]


def group_message(text: str, chat_id: int = -100777, user_id: int = 9001) -> dict:
    update = message(text, user_id=user_id)
    update["message"]["chat"] = {"id": chat_id, "type": "supergroup", "title": "NTE fanlar"}
    return update


async def test_throttle_and_plain_group_messages_ignored(bot, telegram) -> None:  # noqa: ANN001
    before = len(telegram.calls)
    await bot.handle_update(group_message("salom hammaga"))
    await bot.handle_update(group_message("/kodlar@SomeOtherBot"))
    assert len(telegram.calls) == before, "plain text and other bots' commands are ignored in groups"
    for _ in range(25):
        await bot.handle_update(callback("noop", user_id=9500))
    assert telegram.last("answerCallbackQuery")["text"] == "Biroz sekinroq 🙂"


async def test_group_commands_answer_and_register_the_group(bot, telegram, app) -> None:  # noqa: ANN001
    await bot.handle_update(group_message("/kodlar@NTEUZB_assistant_bot"))
    reply = telegram.last("sendMessage")
    assert reply["chat_id"] == -100777 and "promokod" in reply["text"].lower()
    assert reply["reply_parameters"]["message_id"]
    assert reply["reply_markup"]["inline_keyboard"][0][0]["url"].endswith("?start=codes")
    await bot.handle_update(group_message("/personaj adl"))
    reply = telegram.last("sendMessage")
    assert "<b>Adler</b>" in reply["text"] and reply["reply_markup"]["inline_keyboard"][0][0]["url"].endswith("start=c_adler")
    await bot.handle_update(group_message("/personaj"))
    picker = telegram.last("sendMessage")
    assert "Personajni tanlang" in picker["text"]
    buttons = [b for row in picker["reply_markup"]["inline_keyboard"] for b in row]
    adler = next(b for b in buttons if b["text"] == "Adler")
    assert adler["callback_data"] == "gk:c:adler" and all(len(r) <= 3 for r in picker["reply_markup"]["inline_keyboard"])
    press = callback(adler["callback_data"])
    press["callback_query"]["message"]["chat"] = {"id": -100777, "type": "supergroup"}
    await bot.handle_update(press)
    card = telegram.last("sendMessage")
    assert card["chat_id"] == -100777 and "<b>Adler</b>" in card["text"] and card["reply_parameters"]["message_id"] == 55
    await bot.handle_update(group_message("/a"))
    arcs = telegram.last("sendMessage")
    assert "Arcni tanlang" in arcs["text"] and arcs["reply_markup"]["inline_keyboard"][-1][-1]["callback_data"] == "gl:a:2"
    turn = callback("gl:a:3")
    turn["callback_query"]["message"]["chat"] = {"id": -100777, "type": "supergroup"}
    await bot.handle_update(turn)
    page3 = telegram.last("editMessageText")
    assert "gk:a:arc_fork_GoldRecord" in str(page3["reply_markup"]) and page3["reply_markup"]["inline_keyboard"][-1][0]["callback_data"] == "gl:a:2"
    await bot.handle_update(group_message("/yangilik"))
    assert "yangiliklar" in telegram.last("sendMessage")["text"].lower()
    group = await app.state.nteuzb.db.run(lambda c: c.one("SELECT * FROM group_chats WHERE chat_id = -100777"))
    assert group and group["is_active"] == 1 and group["title"] == "NTE fanlar"


async def test_bot_added_and_removed_from_group(bot, telegram, app) -> None:  # noqa: ANN001
    def member_update(old: str, new: str) -> dict:
        return {"update_id": 991, "my_chat_member": {
            "chat": {"id": -100888, "type": "group", "title": "Klan"}, "from": {"id": 9001, "first_name": "D"},
            "old_chat_member": {"status": old}, "new_chat_member": {"status": new}}}
    await bot.handle_update(member_update("left", "member"))
    welcome = telegram.last("sendMessage")
    assert welcome["chat_id"] == -100888 and "/kodlar" in welcome["text"]
    db = app.state.nteuzb.db
    assert (await db.run(lambda c: c.one("SELECT * FROM group_chats WHERE chat_id = -100888")))["added_by"] == 9001
    await bot.handle_update(member_update("member", "kicked"))
    assert (await db.run(lambda c: c.scalar("SELECT is_active FROM group_chats WHERE chat_id = -100888"))) == 0


async def test_dispatcher_dedup_and_webhook_secret(bot, telegram) -> None:  # noqa: ANN001
    dispatcher = Dispatcher(bot)
    assert not dispatcher.is_duplicate(1) and dispatcher.is_duplicate(1)
    secret = "W" * 10 + "e5Rt8YuI0pQaSdFgHjKlZx"
    settings = load_bot_settings({"BOT_TOKEN": "123456789:AAH" + "x9Lk2Qw8Er5Ty1Ui7Op3As6Df0Gh4Jk2Lz",
                                  "BOT_INTERNAL_SECRET": "Kx81" + "a9Fz" * 8, "BOT_MODE": "webhook",
                                  "WEBHOOK_URL": "https://bot.example/telegram/webhook", "WEBHOOK_SECRET": secret})
    webhook = create_webhook_app(settings, bot=bot, telegram=telegram, register=False)
    client = AsgiClient(webhook)
    import anyio

    async with anyio.create_task_group() as group:
        lifespan_messages = [{"type": "lifespan.startup"}]
        sent: list[dict] = []

        async def receive():  # noqa: ANN202
            if lifespan_messages:
                return lifespan_messages.pop()
            await anyio.sleep_forever()

        async def send(event):  # noqa: ANN001, ANN202
            sent.append(event)

        group.start_soon(webhook, {"type": "lifespan", "asgi": {"version": "3.0"}, "state": {}}, receive, send)
        while not sent:
            await anyio.sleep(0.01)
        assert (await client.post("/telegram/webhook", json=message("/help"))).status == 401
        wrong = await client.post("/telegram/webhook", json=message("/help"),
                                  headers={"x-telegram-bot-api-secret-token": "nope"})
        assert wrong.status == 401
        ok = await client.post("/telegram/webhook", json=message("/help"), headers={"x-telegram-bot-api-secret-token": secret})
        assert ok.status == 200
        for _ in range(100):
            if any("Yordam" in p.get("text", "") for _, p in telegram.calls):
                break
            await anyio.sleep(0.02)
        assert any("❓ <b>Yordam</b>" in p.get("text", "") for _, p in telegram.calls)
        group.cancel_scope.cancel()


def test_bot_config_validation() -> None:
    with pytest.raises(ConfigError, match="BOT_TOKEN"):
        load_bot_settings({"BOT_INTERNAL_SECRET": "Kx81" + "a9Fz" * 8})
    with pytest.raises(ConfigError, match="WEBHOOK_URL"):
        load_bot_settings({"BOT_TOKEN": "123456789:AAH" + "x9Lk2Qw8Er5Ty1Ui7Op3As6Df0Gh4Jk2Lz",
                           "BOT_INTERNAL_SECRET": "Kx81" + "a9Fz" * 8, "BOT_MODE": "webhook"})
    settings = load_bot_settings({"BOT_TOKEN": "123456789:AAH" + "x9Lk2Qw8Er5Ty1Ui7Op3As6Df0Gh4Jk2Lz",
                                  "BOT_INTERNAL_SECRET": "Kx81" + "a9Fz" * 8, "MINI_APP_URL": "http://insecure"})
    assert settings.mini_app_url == "" and len(COMMANDS) >= 10


async def test_start_deep_link_opens_the_item(bot, telegram) -> None:  # noqa: ANN001
    await bot.handle_update(message("/start c_adler"))
    screen = telegram.last_screen()
    assert "Adler" in screen.get("text", screen.get("caption", ""))
    await bot.handle_update(message("/start codes"))
    assert "promokod" in telegram.last_screen()["text"].lower()
    await bot.handle_update(message("/start c_../../x"))
    assert "Assalomu alaykum" in telegram.last("sendMessage")["text"] or "Yana xush" in telegram.last("sendMessage")["text"]


async def test_inline_mode_returns_shareable_cards(bot, telegram) -> None:  # noqa: ANN001
    await bot.handle_update(inline("adl"))
    answer = telegram.last("answerInlineQuery")
    results = answer["results"]
    adler = next(r for r in results if r["id"] == "c:adler")
    assert adler["type"] == "article" and adler["title"] == "Adler"
    assert "<b>Adler</b>" in adler["input_message_content"]["message_text"]
    assert adler["reply_markup"]["inline_keyboard"][0][0]["url"] == "https://t.me/NTEUZB_assistant_bot?start=c_adler"
    assert answer["button"]["web_app"]["url"] == "https://miniapp.example"
    assert len({r["id"] for r in results}) == len(results) and all(len(r["id"]) <= 64 for r in results)
    await bot.handle_update(inline(""))
    assert telegram.last("answerInlineQuery")["results"], "empty query shows codes/characters"
    await bot.handle_update(inline("zzqqxx"))
    empty = telegram.last("answerInlineQuery")
    assert empty["results"] == [] and empty["button"]["start_parameter"] == "search"


async def test_text_search_uses_every_section(bot, telegram) -> None:  # noqa: ANN001
    await bot.handle_update(message("umbrella"))
    data = {b.get("callback_data") for b in telegram.buttons(telegram.last("sendMessage"))}
    assert "a:i:arc_fork_yuren" in data


async def test_admin_menu_links_and_shows_actions(bot, telegram) -> None:  # noqa: ANN001
    from apps.backend.tests.conftest import ADMIN_PASSWORD
    await bot.handle_update(message("/admin"))
    assert "/admin parol" in telegram.last("sendMessage")["text"]
    await bot.handle_update(message("/admin wrong-password-1234567890"))
    assert telegram.last("deleteMessage"), "a message with a password is deleted"
    assert "noto‘g‘ri" in telegram.last("sendMessage")["text"]
    await bot.handle_update(message(f"/admin {ADMIN_PASSWORD}"))
    menu = telegram.last("sendMessage")
    assert ADMIN_PASSWORD not in menu["text"] and "Admin menyu" in menu["text"] and "SuperAdmin" in menu["text"]
    buttons = [b for row in menu["reply_markup"]["inline_keyboard"] for b in row]
    data = {b.get("callback_data") for b in buttons}
    assert {"adm:promo", "adm:bc", "adm:menu", "adm:unlink"} <= data
    assert any(b.get("web_app", {}).get("url", "").endswith("/admin-panel/") for b in buttons)
    assert any("telegram-login?t=" in b.get("url", "") for b in buttons)
    deletes = sum(1 for name, _ in telegram.calls if name == "deleteMessage")
    await bot.handle_update(message("/admin"))
    assert "Admin menyu" in telegram.last("sendMessage")["text"]
    assert sum(1 for name, _ in telegram.calls if name == "deleteMessage") == deletes, "bare /admin is not deleted"
    await bot.handle_update(callback("adm:unlink"))
    await bot.handle_update(message("/admin"))
    assert "/admin parol" in telegram.last("sendMessage")["text"]
    assert "admin" not in {name for name, _ in COMMANDS}, "/admin is not advertised in the command menu"


async def test_admin_adds_promo_code_step_by_step(bot, telegram, app) -> None:  # noqa: ANN001
    import uuid
    from apps.backend.tests.conftest import ADMIN_PASSWORD
    await bot.handle_update(message(f"/admin {ADMIN_PASSWORD}"))
    await bot.handle_update(callback("adm:promo"))
    await bot.handle_update(message("bad code!"))
    assert "lotin harf" in telegram.last("sendMessage")["text"]
    code = "BOT" + uuid.uuid4().hex[:6].upper()
    await bot.handle_update(message(code))
    assert "Manba havolasini" in telegram.last("sendMessage")["text"]
    await bot.handle_update(message("t.me/nteuzb"))
    assert "https://" in telegram.last("sendMessage")["text"]
    await bot.handle_update(message("https://t.me/nteuzb/42"))
    await bot.handle_update(callback("adm:skip"))
    confirm = telegram.last("sendMessage")
    assert code in confirm["text"] and "adm:ok:promo" in {b.get("callback_data") for b in telegram.buttons(confirm)}
    await bot.handle_update(callback("adm:ok:promo"))
    assert "qo‘shildi" in telegram.last_screen()["text"]
    await bot.handle_update(callback("adm:ok:promo"))
    assert telegram.last("answerCallbackQuery")["text"] == "Bu tugma eskirgan. /admin ni yozing.", "no double submit"
    codes = {item["code"] for item in (await bot.api.promocodes("active"))["items"]}
    assert code in codes


async def test_admin_broadcast_preview_then_send(bot, telegram, app) -> None:  # noqa: ANN001
    from apps.backend.tests.conftest import ADMIN_PASSWORD
    await bot.handle_update(message(f"/admin {ADMIN_PASSWORD}"))
    await bot.handle_update(callback("adm:bc"))
    await bot.handle_update(message("Turnir!\nShanba kuni soat 18:00"))
    preview = telegram.last("sendMessage")
    assert "<b>Turnir!</b>" in preview["text"] and "kishiga yuboriladi" in preview["text"]
    await bot.handle_update(callback("adm:ok:bc"))
    assert "navbatga qo‘yildi" in telegram.last_screen()["text"]
    row = await app.state.nteuzb.db.run(lambda c: c.one("SELECT * FROM broadcasts ORDER BY id DESC LIMIT 1"))
    assert row["title"] == "Turnir!" and row["status"] == "scheduled"
    await bot.handle_update(callback("adm:bc"))
    await bot.handle_update(message("/cancel"))
    await bot.handle_update(message("Adler"))
    assert "kishiga" not in telegram.last("sendMessage")["text"], "after /cancel text is a normal search again"


def reply_to_bot(text: str, prompt: str, chat_id: int = -100777) -> dict:
    update = group_message(text, chat_id=chat_id)
    update["message"]["reply_to_message"] = {"message_id": 5, "text": prompt,
                                             "from": {"id": 1, "is_bot": True, "username": "NTEUZB_assistant_bot"}}
    return update


async def test_group_reply_flow_arc_search_guides_and_game(bot, telegram) -> None:  # noqa: ANN001
    from apps.bot.handlers import GROUP_PROMPTS
    await bot.handle_update(reply_to_bot("Adler", GROUP_PROMPTS["character"]))  # replies to the older name prompt still work
    card = telegram.last("sendMessage")
    assert "<b>Adler</b>" in card["text"] and "Jihozlash tavsiyasi" in card["text"]
    assert "Ko‘rsatilmagan".lower() not in card["text"].lower()
    before = len(telegram.calls)
    await bot.handle_update(reply_to_bot("Adler", "some other bot text"))
    await bot.handle_update(group_message("Adler"))
    assert len(telegram.calls) == before, "plain messages and replies to other texts are ignored"
    await bot.handle_update(group_message("/arc Umbrella"))
    arc = telegram.last("sendMessage")
    assert "<b>Umbrella</b>" in arc["text"] and "Adler" in arc["text"], "Arc card lists who it suits"
    assert arc["reply_markup"]["inline_keyboard"][0][0]["url"].endswith("start=a_arc_fork_yuren")
    await bot.handle_update(reply_to_bot("umbrella", GROUP_PROMPTS["search"]))
    found = telegram.last("sendMessage")["text"]
    assert "Arclar" in found and "start=a_arc_fork_yuren" in found
    await bot.handle_update(group_message("/arc zzqqxx"))
    assert "topilmadi" in telegram.last("sendMessage")["text"]
    await bot.handle_update(group_message("/qollanma"))
    assert "Qo‘llanmalar" in telegram.last("sendMessage")["text"]
    await bot.handle_update(group_message("/versiya"))
    assert "1.5" in telegram.last("sendMessage")["text"]
    await bot.handle_update(group_message("/yordam"))
    assert "/a Umbrella" in telegram.last("sendMessage")["text"]


async def test_cards_are_sent_as_portrait_photos(bot, telegram) -> None:  # noqa: ANN001
    bot.media_base = "https://api.example"  # production serves the API over https
    await bot.handle_update(group_message("/personaj Adler"))
    photo = telegram.last("sendPhoto")
    assert photo["photo"] == "https://api.example/api/v1/media/character/adler.jpg?v=3"
    assert "<b>Adler</b>" in photo["caption"] and len(photo["caption"]) <= 1024
    await bot.handle_update(callback("c:i:adler"))
    assert telegram.last("sendPhoto")["photo"].endswith("/media/character/adler.jpg?v=3")
