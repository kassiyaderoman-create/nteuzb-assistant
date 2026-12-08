"""NTEUZB Telegram bot: update handling, menus and screens (Uzbek UI).

Framework-free on purpose (see docs/ARCHITECTURE.md): `BotApp.handle_update`
takes a raw Telegram update dict, talks to the NTEUZB API through `Backend`
and replies through a Telegram API object. Both are injected, so every screen
is tested end to end without network access.

Callback data (<= 64 bytes): "<section>:<action>:<args>", e.g. "n:l:2:update",
"c:i:adler", "f:character:adler" (toggle favourite), "s:t:news".
"""

from __future__ import annotations

import html
import logging
import re
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlsplit

from shared.telegram_api import TelegramError
from .backend import Backend, BackendError

log = logging.getLogger("nteuzb.bot")
TASHKENT = timezone(timedelta(hours=5))
E = html.escape

# Inline menu: only what the persistent reply keyboard (REPLY_KEYBOARD) does not already show.
MENU = [
    [("🎬 Videoqo‘llanmalar", "v:l:1"), ("🎮 O‘yin haqida", "game")],
    [("🔔 Bildirishnomalar", "s:v"), ("⚙️ Sozlamalar", "prof")],
    [("❓ Yordam", "help")],
]
# Persistent reply keyboard under the input field: one tap to every main section.
REPLY_KEYBOARD = [
    [("📰 Yangiliklar", "n:l:1"), ("🎁 Promokodlar", "p:l:active")],
    [("🧑‍🎤 Personajlar", "c:l:1"), ("🗡 Arclar", "a:l:1")],
    [("📘 Qo‘llanmalar", "g:l:1"), ("⭐ Sevimlilar", "fav")],
    [("🔍 Qidiruv", "search"), ("🏠 Menyu", "menu")],
]
REPLY_ROUTES = {label: data for row in REPLY_KEYBOARD for label, data in row}
SEARCH_HINT = "🔍 Qidirish uchun personaj, Arc, qo‘llanma yoki yangilik nomini yozing (masalan, <i>Adler</i>)."


def reply_keyboard() -> dict[str, Any]:
    return {"keyboard": [[{"text": label} for label, _ in row] for row in REPLY_KEYBOARD],
            "resize_keyboard": True, "is_persistent": True, "input_field_placeholder": "Bo‘lim tanlang yoki nom yozing"}


NEWS_FILTERS = [("Barchasi", ""), ("Yangilanish", "update"), ("Tadbir", "event"), ("Jamoa", "community")]
GUIDE_FILTERS = [("Barchasi", ""), ("Boshlang‘ich", "beginner"), ("Shahar", "city"), ("Missiyalar", "mission")]
PREF_LABELS = {"news": "Yangiliklar", "promocodes": "Yangi promokodlar", "updates": "O‘yin yangilanishlari",
               "announcements": "Jamoa e’lonlari"}
FAV_TYPES = {"news": ("📰", "n:i:"), "character": ("🧑‍🎤", "c:i:"), "arc": ("🗡", "a:i:"), "guide": ("📘", "g:i:"),
             "video": ("🎬", "v:i:")}
COMMANDS = [("start", "Botni ishga tushirish"), ("menu", "Asosiy menyu"), ("news", "So‘nggi yangiliklar"),
            ("codes", "Faol promokodlar"), ("characters", "Personajlar"), ("arcs", "Arc katalogi"),
            ("guides", "Qo‘llanmalar"), ("videos", "Videoqo‘llanmalar"), ("favorites", "Sevimlilar"),
            ("settings", "Bildirishnoma sozlamalari"), ("feedback", "Fikr yoki xato yuborish"),
            ("help", "Yordam"), ("cancel", "Amalni bekor qilish")]
COMMAND_ROUTES = {"menu": "menu", "news": "n:l:1", "codes": "p:l:active", "characters": "c:l:1", "arcs": "a:l:1",
                  "guides": "g:l:1", "videos": "v:l:1", "favorites": "fav", "settings": "s:v", "help": "help",
                  "about": "game", "profile": "prof"}

START_PAYLOADS = {"c": "c:i:", "a": "a:i:", "g": "g:i:", "n": "n:i:", "v": "v:i:"}
PAYLOAD_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def has_value(value: str | None) -> bool:
    """False for placeholders like 'Manbada … ko‘rsatilmagan' that tell the reader nothing."""
    text = (value or "").strip().lower().replace("'", "‘").replace("’", "‘")
    return bool(text) and "ko‘rsatilmagan" not in text and text not in ("—", "-", "noma‘lum")


def start_route(payload: str) -> str | None:
    """'c_adler' -> 'c:i:adler'; 'codes' -> active promo codes; anything else -> None."""
    if payload == "codes":
        return "p:l:active"
    prefix, _, item_id = payload.partition("_")
    if prefix in START_PAYLOADS and item_id and PAYLOAD_RE.match(payload):
        return START_PAYLOADS[prefix] + item_id
    return None


PICKER_PAGE = 24  # names per page in the /p and /a pickers (3 per row)
PICKER_TITLES = {"c": "🧑‍🎤 <b>Personajni tanlang</b>\nYoki nomini yozing: <code>/p Adler</code>",
                 "a": "🗡 <b>Arcni tanlang</b>\nYoki nomini yozing: <code>/a Umbrella</code>"}

# Commands the bot answers in group chats (privacy mode: it only sees commands and replies to itself there).
GROUP_COMMANDS = {"kodlar": "codes", "promokod": "codes", "promokodlar": "codes", "codes": "codes", "k": "codes",
                  "p": "character", "a": "arc",
                  "yangilik": "news", "yangiliklar": "news", "news": "news",
                  "personaj": "character", "character": "character", "characters": "character",
                  "arc": "arc", "arclar": "arc", "arcs": "arc",
                  "qidir": "search", "qidiruv": "search", "search": "search",
                  "qollanma": "guide", "qollanmalar": "guide", "guides": "guide",
                  "versiya": "game", "banner": "game", "oyin": "game", "game": "game",
                  "yordam": "help", "help": "help", "start": "help"}
GROUP_PROMPTS = {"character": "🔎 Personaj nomini shu xabarga javob qilib yozing (masalan: Adler).",
                 "arc": "🔎 Arc nomini shu xabarga javob qilib yozing (masalan: Umbrella).",
                 "search": "🔎 Nima qidiramiz? Shu xabarga javob qilib yozing."}
GROUP_COMMAND_MENU = [("p", "Personajlar ro‘yxati (yoki /p Adler)"), ("a", "Arclar ro‘yxati (yoki /a Umbrella)"),
                      ("kodlar", "Faol promokodlar"), ("yangilik", "So‘nggi yangiliklar"),
                      ("personaj", "Personaj: /personaj Adler"), ("arc", "Arc: /arc Umbrella"),
                      ("qidir", "Hamma joydan qidirish"), ("qollanma", "Qo‘llanmalar"),
                      ("versiya", "O‘yin versiyasi va bannerlar"), ("yordam", "Bot haqida")]
GROUP_WELCOME = ("👋 Salom! Men <b>Akane Rin</b> — NTEUZB jamoasining Neverness to Everness bo‘yicha o‘zbekcha yordamchisi.\n\n"
                 "<b>Guruhda buyruqlar:</b>\n"
                 "/p — personajlar ro‘yxati, bittasini tanlang (yoki /p Adler)\n"
                 "/a — Arclar ro‘yxati (yoki /a Umbrella)\n"
                 "/kodlar — faol promokodlar\n"
                 "/qidir nom — hamma bo‘limdan qidirish\n"
                 "/qollanma — qo‘llanmalar\n"
                 "/yangilik — so‘nggi yangiliklar\n"
                 "/versiya — o‘yin versiyasi va bannerlar\n\n"
                 "Nomni keyin yozmoqchi bo‘lsangiz, buyruqni o‘zini yuboring va mening xabarimga javob qilib yozing.\n"
                 "Yangi promokod yoki yangilik chiqsa, shu yerga e’lon qilaman. "
                 "Istalgan chatda <code>@{bot} nom</code> deb yozib kartochka ulashish ham mumkin.")

ERROR_TEXT = "⚠️ Ma’lumotni hozir yuklab bo‘lmadi. Birozdan keyin qayta urinib ko‘ring."
NOT_FOUND_TEXT = "Bu ma’lumot topilmadi yoki o‘chirilgan."
BLOCKED_TEXT = "Hisobingiz administrator tomonidan cheklangan. Savollar bo‘lsa, @nteuzbchat orqali murojaat qiling."


def kb(rows: list[list[dict[str, Any]]]) -> dict[str, Any]:
    return {"inline_keyboard": [row for row in rows if row]}


def btn(text: str, data: str) -> dict[str, Any]:
    assert len(data.encode()) <= 64, data
    return {"text": text, "callback_data": data}


def url_btn(text: str, url: str | None) -> dict[str, Any] | None:
    return {"text": text, "url": url} if url and url.startswith("https://") else None


def back(data: str = "menu", text: str = "⬅️ Orqaga") -> list[dict[str, Any]]:
    row = [btn(text, data)]
    if data != "menu":
        row.append(btn("🏠 Menyu", "menu"))
    return row


def fmt_date(value: str | None) -> str:
    if not value:
        return "—"
    if len(value) == 10:
        return ".".join(reversed(value.split("-")))
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(TASHKENT)
    except ValueError:
        return value
    return moment.strftime("%d.%m.%Y %H:%M")


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def pager_row(page: int, pages: int, prefix: str, suffix: str = "") -> list[dict[str, Any]]:
    row = []
    if page > 1:
        row.append(btn("◀️", f"{prefix}:{page - 1}{suffix}"))
    if pages > 1:
        row.append(btn(f"{page}/{pages}", "noop"))
    if page < pages:
        row.append(btn("▶️", f"{prefix}:{page + 1}{suffix}"))
    return row


class Throttle:
    def __init__(self, limit: int = 20, window: float = 10.0) -> None:
        self.limit, self.window = limit, window
        self.hits: OrderedDict[int, list[float]] = OrderedDict()

    def allow(self, user_id: int, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        hits = [t for t in self.hits.get(user_id, []) if t > current - self.window]
        hits.append(current)
        self.hits[user_id] = hits
        self.hits.move_to_end(user_id)
        while len(self.hits) > 20000:
            self.hits.popitem(last=False)
        return len(hits) <= self.limit


class BotApp:
    def __init__(self, telegram: Any, backend: Backend, mini_app_url: str = "", site_url: str = "",
                 bot_username: str = "NTEUZB_assistant_bot") -> None:
        self.tg = telegram
        self.api = backend
        self.mini_app_url = mini_app_url
        self.site_url = site_url
        self.bot_username = bot_username.lstrip("@")
        self.media_base = getattr(backend, "base", "")  # public API origin serving share-card pictures
        self.throttle = Throttle()
        self.states: dict[int, tuple[str, float]] = {}   # chat_id -> (state, expires); single-process FSM
        self.admin_drafts: dict[int, dict[str, str]] = {}  # chat_id -> promo code / broadcast being prepared
        self.group_throttle = Throttle(limit=12, window=60.0)
        self.known: dict[int, tuple[bool, float]] = {}  # telegram_id -> (is_blocked, checked_at)

    # ----- plumbing -------------------------------------------------------------------------
    async def handle_update(self, update: dict[str, Any]) -> None:
        try:
            if "callback_query" in update:
                await self._on_callback(update["callback_query"])
            elif "inline_query" in update:
                await self._on_inline_query(update["inline_query"])
            elif "message" in update and update["message"].get("chat", {}).get("type") == "private":
                await self._on_message(update["message"])
            elif "my_chat_member" in update:
                await self._on_membership(update["my_chat_member"])
            elif "message" in update and update["message"].get("chat", {}).get("type") in ("group", "supergroup"):
                try:
                    await self._on_group_message(update["message"])
                except TelegramError as error:  # e.g. no right to write in that group: not a user block
                    log.warning("Group %s: %s", update["message"]["chat"].get("id"), error)
        except TelegramError as error:
            if error.is_blocked:
                user = (update.get("message") or update.get("callback_query") or {}).get("from") or {}
                if user.get("id"):
                    await self.api.mark_bot_blocked(user["id"])
            else:
                log.warning("Telegram error while handling update %s: %s", update.get("update_id"), error)
        except Exception:  # noqa: BLE001 - one bad update must not stop the bot
            log.exception("Failed to handle update %s", update.get("update_id"))

    async def _ensure_user(self, user: dict[str, Any], force: bool = False) -> tuple[bool, bool]:
        """Registers/refreshes the user (once per process per 10 min). Returns (is_new, is_blocked)."""
        cached = self.known.get(user["id"])
        if cached and not force and time.monotonic() - cached[1] < 600:
            return False, cached[0]
        result = await self.api.upsert_user(user)
        self.known[user["id"]] = (bool(result.get("is_blocked")), time.monotonic())
        return bool(result.get("is_new")), bool(result.get("is_blocked"))

    def _state(self, chat_id: int) -> str | None:
        entry = self.states.get(chat_id)
        if entry and entry[1] > time.monotonic():
            return entry[0]
        self.states.pop(chat_id, None)
        return None

    async def _show(self, chat_id: int, message_id: int | None, text: str, markup: dict[str, Any] | None,
                    photo: str | None = None) -> None:
        if photo and photo.startswith("https://") and len(text) <= 1024:
            try:
                await self.tg.send_photo(chat_id, photo, text, reply_markup=markup)
                return
            except TelegramError as error:
                log.info("Photo failed, sending text: %s", error)
        if message_id is not None:
            try:
                await self.tg.edit_message_text(chat_id, message_id, text, reply_markup=markup)
                return
            except TelegramError as error:
                if error.is_not_modified:
                    return
                if error.status != 400:
                    raise
                # e.g. the previous screen was a photo: send a fresh message instead
        await self.tg.send_message(chat_id, clip(text, 4096), reply_markup=markup)

    # ----- messages -------------------------------------------------------------------------
    async def _on_message(self, message: dict[str, Any]) -> None:
        user, chat_id = message.get("from") or {}, message["chat"]["id"]
        if not user.get("id") or user.get("is_bot"):
            return
        if not self.throttle.allow(user["id"]):
            return
        text = (message.get("text") or "").strip()
        command = text.split()[0].split("@")[0].lstrip("/").lower() if text.startswith("/") else None
        try:
            is_new, blocked = await self._ensure_user(user, force=command == "start")
        except BackendError:
            await self.tg.send_message(chat_id, ERROR_TEXT)
            return
        if blocked:
            await self.tg.send_message(chat_id, BLOCKED_TEXT)
            return
        if command == "start":
            self.states.pop(chat_id, None)
            parts = text.split(maxsplit=1)
            route = start_route(parts[1].strip()) if len(parts) > 1 else None
            if route:  # opened from a shared card: show that item right away
                await self.tg.send_message(chat_id, "⌨️ Pastdagi tugmalar orqali istalgan bo‘limga o‘ting.",
                                           reply_markup=reply_keyboard())
                await self._route(route, chat_id, None, user)
                return
            await self._welcome(chat_id, user, is_new)
            return
        if command == "cancel":
            self.states.pop(chat_id, None)
            self.admin_drafts.pop(chat_id, None)
            await self.tg.send_message(chat_id, "Amal bekor qilindi.", reply_markup=kb([back()]))
            return
        if command == "feedback":
            return await self._ask_feedback(chat_id, None)
        if command == "admin":
            return await self._admin(chat_id, message, text)
        if command in COMMAND_ROUTES:
            self.states.pop(chat_id, None)
            return await self._route(COMMAND_ROUTES[command], chat_id, None, user)
        if command:
            await self.tg.send_message(chat_id, "Bunday buyruq yo‘q. /help orqali ro‘yxatni ko‘ring.", reply_markup=kb([back()]))
            return
        if text in REPLY_ROUTES:
            self.states.pop(chat_id, None)
            if REPLY_ROUTES[text] == "search":
                await self.tg.send_message(chat_id, SEARCH_HINT, reply_markup=reply_keyboard())
                return
            return await self._route(REPLY_ROUTES[text], chat_id, None, user)
        state = self._state(chat_id)
        if state and state.startswith("adm:"):
            return await self._admin_step(chat_id, user, state, text)
        if state == "feedback":
            return await self._save_feedback(chat_id, user, text)
        if state and state.startswith("search:"):
            self.states.pop(chat_id, None)
            return await self._search_section(chat_id, state.split(":", 1)[1], text)
        if text:
            return await self._global_search(chat_id, text)
        await self.tg.send_message(chat_id, "Menyudan bo‘limni tanlang.", reply_markup=self._menu_markup())

    async def _welcome(self, chat_id: int, user: dict[str, Any], is_new: bool) -> None:
        name = E(user.get("first_name") or "do‘stim")
        intro = (f"Assalomu alaykum, <b>{name}</b>! 👋\n\n" if is_new else f"Yana xush kelibsiz, <b>{name}</b>! 👋\n\n")
        text = (intro + "Men <b>Akane Rin</b> — NTEUZB jamoasining Neverness to Everness o‘yinchilari uchun o‘zbekcha yordamchisi.\n\n"
                "Bu yerda yangiliklar, tasdiqlangan promokodlar, personajlar, Arc katalogi, qo‘llanmalar va videolar bor. "
                "Sevimlilaringizni saqlang va yangi promokodlar haqida birinchi bo‘lib xabar oling.\n\n"
                "⌨️ Bo‘limlar pastdagi tugmalarda. Videolar, sozlamalar va yordam — «🏠 Menyu»da. "
                "Istalgan chatda <code>@" + E(self.bot_username) + " Adler</code> deb yozib, kartochkani do‘stlarga ulashing.")
        await self.tg.send_message(chat_id, text, reply_markup=reply_keyboard())

    def _menu_markup(self) -> dict[str, Any]:
        rows = [[btn(text, data) for text, data in row] for row in MENU]
        if self.mini_app_url:
            rows.insert(0, [{"text": "📱 Mini App’ni ochish", "web_app": {"url": self.mini_app_url}}])
        return kb(rows)

    # ----- callbacks ------------------------------------------------------------------------
    async def _on_callback(self, query: dict[str, Any]) -> None:
        user, data = query.get("from") or {}, query.get("data") or ""
        message = query.get("message") or {}
        chat_id, message_id = (message.get("chat") or {}).get("id"), message.get("message_id")
        if not user.get("id") or chat_id is None:
            await self.tg.answer_callback_query(query["id"])
            return
        if not self.throttle.allow(user["id"]):
            await self.tg.answer_callback_query(query["id"], "Biroz sekinroq 🙂")
            return
        try:
            _, blocked = await self._ensure_user(user)
        except BackendError:
            await self.tg.answer_callback_query(query["id"], "Server bilan aloqa yo‘q. Keyinroq urinib ko‘ring.", show_alert=True)
            return
        if blocked:
            await self.tg.answer_callback_query(query["id"], BLOCKED_TEXT, show_alert=True)
            return
        toast = await self._route(data, chat_id, message_id, user)
        await self.tg.answer_callback_query(query["id"], toast)

    async def _route(self, data: str, chat_id: int, message_id: int | None, user: dict[str, Any]) -> str | None:
        parts = data.split(":")
        section = parts[0]
        try:
            if data == "noop":
                return None
            if section == "menu":
                await self._show(chat_id, message_id, "🏠 <b>Menyu</b>\n\nAsosiy bo‘limlar pastdagi tugmalarda. Bu yerda qolganlari:",
                             self._menu_markup())
            elif section == "n":
                await (self._news_list(chat_id, message_id, int(parts[2]), parts[3] if len(parts) > 3 else "", user)
                       if parts[1] == "l" else self._news_item(chat_id, message_id, parts[2], user))
            elif section == "p":
                await self._promos(chat_id, message_id, parts[2], user)
            elif section == "c":
                await (self._characters(chat_id, message_id, int(parts[2]), parts[3] if len(parts) > 3 else "", user)
                       if parts[1] == "l" else self._character(chat_id, message_id, parts[2], user))
            elif section == "a":
                await (self._arcs(chat_id, message_id, int(parts[2]), parts[3] if len(parts) > 3 else "", user)
                       if parts[1] == "l" else self._arc(chat_id, message_id, parts[2], user))
            elif section == "g":
                await (self._guides(chat_id, message_id, int(parts[2]), parts[3] if len(parts) > 3 else "", user)
                       if parts[1] == "l" else self._guide(chat_id, message_id, parts[2], user))
            elif section == "v":
                await (self._videos(chat_id, message_id, int(parts[2]), user) if parts[1] == "l"
                       else self._video(chat_id, message_id, parts[2], user))
            elif section == "game":
                await self._game(chat_id, message_id, user)
            elif section == "fav":
                await self._favorites(chat_id, message_id, user)
            elif section == "f":
                return await self._toggle_favorite(chat_id, message_id, parts[1], ":".join(parts[2:]), user)
            elif section == "s":
                if parts[1] == "t":
                    return await self._toggle_pref(chat_id, message_id, parts[2], user)
                await self._settings(chat_id, message_id, user)
            elif section == "prof":
                await self._profile(chat_id, message_id, user)
            elif section == "help":
                await self._help(chat_id, message_id)
            elif section == "fb":
                await self._ask_feedback(chat_id, message_id)
            elif section == "gl":
                text_out, markup = await self._picker(parts[1], int(parts[2]))
                await self._show(chat_id, message_id, text_out, markup)
            elif section == "gk":
                await self._picked(chat_id, message_id, parts[1], ":".join(parts[2:]))
            elif section == "adm":
                return await self._admin_callback(chat_id, message_id, user, parts[1:])
            elif section == "q":
                self.states[chat_id] = ("search:" + parts[1], time.monotonic() + 300)
                await self.tg.send_message(chat_id, "🔍 Qidirish uchun nom yozing (masalan, <i>Adler</i>). Bekor qilish: /cancel")
            else:
                return "Bu tugma eskirgan. /menu ni bosing."
        except BackendError as error:
            if error.status == 404:
                await self._show(chat_id, message_id, NOT_FOUND_TEXT, kb([back()]))
            else:
                await self._show(chat_id, message_id, ERROR_TEXT, kb([[btn("🔄 Qayta urinish", data)], back()]))
        except (ValueError, IndexError):
            return "Bu tugma eskirgan. /menu ni bosing."
        return None

    # ----- news ---------------------------------------------------------------------------------
    async def _news_list(self, chat_id: int, message_id: int | None, page: int, category: str, user: dict[str, Any],
                         query: str | None = None) -> None:
        data = await self.api.news(page, category or None, query)
        if page == 1 and not query:
            await self.api.event(user["id"], "open_section", "news")
        lines = [f"📰 <b>Yangiliklar</b>" + (f" — «{E(query)}»" if query else "") + "\n"]
        buttons = []
        for index, item in enumerate(data["items"], start=1):
            lines.append(f"<b>{index}.</b> {E(item['title'])}\n<i>{E(item['category_label'])} · {fmt_date(item['date'])}</i>")
            buttons.append(btn(str(index), "n:i:" + item["id"]))
        if not data["items"]:
            lines.append("Hozircha yangilik topilmadi.")
        filters = [btn(("• " if code == category else "") + label, f"n:l:1:{code}") for label, code in NEWS_FILTERS]
        await self._show(chat_id, message_id, "\n\n".join(lines), kb([
            buttons, pager_row(page, data["pages"], "n:l", f":{category}" if category else ""),
            filters[:2], filters[2:], [btn("🔍 Qidirish", "q:news")], back()]))

    async def _news_item(self, chat_id: int, message_id: int | None, news_id: str, user: dict[str, Any]) -> None:
        item = await self.api.news_item(news_id)
        await self.api.event(user["id"], "view_item", "news", news_id)
        is_fav = await self._is_favorite(user["id"], "news", news_id)
        text = (f"📰 <b>{E(item['title'])}</b>\n<i>{E(item['category_label'])} · {fmt_date(item['date'])}</i>\n\n"
                f"{E(item['description'])}" + ("\n\n✅ Rasmiy manba" if item["is_official"] else ""))
        await self._show(chat_id, message_id, text, kb([
            [url_btn("🔗 To‘liq o‘qish", item["url"])] if url_btn("x", item["url"]) else [],
            [self._fav_btn("news", news_id, is_fav)], back("n:l:1", "⬅️ Yangiliklar")]), photo=item.get("image"))

    # ----- promo codes ------------------------------------------------------------------------------
    async def _promos(self, chat_id: int, message_id: int | None, status: str, user: dict[str, Any]) -> None:
        if status not in ("active", "expired"):
            status = "active"
        data = await self.api.promocodes(status)
        await self.api.event(user["id"], "open_section", "promocodes")
        items = data["items"][:15]
        title = "🎁 <b>Faol promokodlar</b>" if status == "active" else "⌛ <b>Muddati o‘tgan promokodlar</b>"
        lines = [title, "Kod tugmasini bossangiz, u nusxalanadi. O‘yinda: <i>Sozlamalar → Promokod</i>.\n"]
        rows = []
        for item in items:
            expiry = f"{fmt_date(item['expiry'])} gacha (Toshkent vaqti)" if item["expiry"] else "muddati ko‘rsatilmagan"
            if item["status"] == "expired":
                expiry = f"muddati tugagan ({fmt_date(item['expiry'])})"
            source = f"<a href=\"{E(item['source_url'])}\">manba</a>" if item.get("source_url", "").startswith("https://") else "manba yo‘q"
            lines.append(f"<code>{E(item['code'])}</code> — {expiry}\nMukofot: manbada ko‘rsatilmagan · {E(item['origin_label'])} · {source}")
            if status == "active":
                rows.append([{"text": f"📋 {item['code']}", "copy_text": {"text": item["code"]}}])
        if not items:
            lines.append("Hozircha faol promokod yo‘q. Yangi kod chiqsa, sizga xabar beramiz (🔔 Bildirishnomalar)."
                         if status == "active" else "Muddati o‘tgan kodlar yo‘q.")
        counts = data["counts"]
        switch = btn(f"⌛ Muddati o‘tganlar ({counts['expired']})", "p:l:expired") if status == "active" \
            else btn(f"🎁 Faollar ({counts['active']})", "p:l:active")
        await self._show(chat_id, message_id, "\n\n".join(lines), kb([*rows, [switch], back()]))

    # ----- characters and arcs --------------------------------------------------------------------------
    async def _characters(self, chat_id: int, message_id: int | None, page: int, rank: str, user: dict[str, Any],
                          query: str | None = None) -> None:
        data = await self.api.characters(page, query, rank or None)
        if page == 1 and not query:
            await self.api.event(user["id"], "open_section", "characters")
        heading = "🧑‍🎤 <b>Personajlar</b>" + (f" — «{E(query)}»" if query else "") + (f" · {rank} daraja" if rank else "")
        names = [btn(item["name"], "c:i:" + item["id"]) for item in data["items"]]
        rows = [names[i:i + 2] for i in range(0, len(names), 2)]
        ranks = [btn(("• " if r == rank else "") + (r or "Barchasi"), f"c:l:1:{r}") for r in ("", "S", "A")] \
            if data["facets"]["ranks"] else []
        text = heading + f"\n\nJami: {data['total']} ta." + ("" if data["items"] else "\n\nHech narsa topilmadi.")
        await self._show(chat_id, message_id, text, kb([
            *rows, pager_row(page, data["pages"], "c:l", f":{rank}" if rank else ""), ranks,
            [btn("🔍 Qidirish", "q:characters")], back()]))

    async def _character(self, chat_id: int, message_id: int | None, character_id: str, user: dict[str, Any]) -> None:
        item = await self.api.character(character_id)
        await self.api.event(user["id"], "view_item", "character", character_id)
        profile = item.get("profile") or {}
        lines = [f"🧑‍🎤 <b>{E(item['name'])}</b>" + (f" — {E(profile['subtitle'])}" if profile.get("subtitle") else "")]
        facts = [("Daraja", item.get("rank")), ("Element", item.get("element")), ("Roli", profile.get("role")),
                 ("Zarar turi", profile.get("damage_type"))]
        lines += [f"<b>{label}:</b> {E(value)}" for label, value in facts if value]
        for pair in [p for p in profile.get("build") or [] if has_value(p["value"])][:4]:
            lines.append(f"<b>{E(pair['label'])}:</b> {E(pair['value'])}")
        if profile.get("story"):
            lines.append("\n" + E(clip(profile["story"][0]["text"], 350)))
        elif item.get("notes", {}) and item["notes"].get("story"):
            lines.append("\n" + E(clip(item["notes"]["story"], 350)))
        is_fav = await self._is_favorite(user["id"], "character", character_id)
        related = [btn("🗡 " + arc["name"], "a:i:" + arc["id"]) for arc in item.get("related_arcs", [])[:2]]
        guides = [btn("📘 " + clip(guide["title"], 30), "g:i:" + guide["id"]) for guide in item.get("related_guides", [])[:2]
                  if len(("g:i:" + guide["id"]).encode()) <= 64]
        await self._show(chat_id, message_id, clip("\n".join(lines), 1024), kb([
            [self._fav_btn("character", character_id, is_fav)], related, guides,
            [b for b in (url_btn("🌐 Saytda to‘liq profil", item.get("page_url")),
                         url_btn("📊 Manba", item.get("source_url"))) if b],
            back("c:l:1", "⬅️ Personajlar")]), photo=self._card("character", character_id) if item.get("image") else None)

    async def _arcs(self, chat_id: int, message_id: int | None, page: int, rank: str, user: dict[str, Any],
                    query: str | None = None) -> None:
        data = await self.api.arcs(page, query, rank or None)
        if page == 1 and not query:
            await self.api.event(user["id"], "open_section", "arcs")
        names = [btn(("" if not item.get("rank") else item["rank"] + " · ") + item["name"], "a:i:" + item["id"])
                 for item in data["items"]]
        ranks = [btn(("• " if r == rank else "") + (r or "Barchasi"), f"a:l:1:{r}") for r in ("", "S", "A", "B")]
        text = ("🗡 <b>Arc katalogi</b>" + (f" — «{E(query)}»" if query else "") + (f" · {rank} daraja" if rank else "")
                + f"\n\nJami: {data['total']} ta." + ("" if data["items"] else "\n\nHech narsa topilmadi."))
        await self._show(chat_id, message_id, text, kb([
            *[names[i:i + 2] for i in range(0, len(names), 2)],
            pager_row(page, data["pages"], "a:l", f":{rank}" if rank else ""), ranks,
            [btn("🔍 Qidirish", "q:arcs")], back()]))

    async def _arc(self, chat_id: int, message_id: int | None, arc_id: str, user: dict[str, Any]) -> None:
        item = await self.api.arc(arc_id)
        await self.api.event(user["id"], "view_item", "arc", arc_id)
        lines = [f"🗡 <b>{E(item['name'])}</b>"]
        if item.get("rank") or item.get("arc_type"):
            lines.append(" · ".join(E(v) for v in (item.get("rank") and item["rank"] + " daraja", item.get("arc_type")) if v))
        for pair in item.get("stats") or []:
            lines.append(f"<b>{E(pair['label'])}:</b> {E(pair['value'])}")
        for effect in item.get("effects") or []:
            lines.append(E(effect))
        if item.get("notes"):
            lines += [E(value) for value in item["notes"].values() if value]
        if not item.get("stats") and not item.get("effects"):
            lines.append("Batafsil ko‘rsatkichlar manba sahifasida.")
        users = [btn("🧑‍🎤 " + c["name"], "c:i:" + c["id"]) for c in item.get("recommended_for", [])[:4]]
        if users:
            lines.append("\n<b>Tavsiya etiladigan personajlar:</b>")
        is_fav = await self._is_favorite(user["id"], "arc", arc_id)
        await self._show(chat_id, message_id, clip("\n".join(lines), 1024), kb([
            [self._fav_btn("arc", arc_id, is_fav)], users[:2], users[2:],
            [b for b in (url_btn("📊 Manba", item.get("stats_source") or item.get("source_url")),) if b],
            back("a:l:1", "⬅️ Arclar")]), photo=self._card("arc", arc_id) if item.get("image") else None)

    # ----- guides and videos -----------------------------------------------------------------------------
    async def _guides(self, chat_id: int, message_id: int | None, page: int, category: str, user: dict[str, Any],
                      query: str | None = None) -> None:
        data = await self.api.guides(page, category or None, query)
        if page == 1 and not query:
            await self.api.event(user["id"], "open_section", "guides")
        rows = [[btn(clip(item["title"], 40), "g:i:" + item["id"])] for item in data["items"]
                if len(("g:i:" + item["id"]).encode()) <= 64]
        filters = [btn(("• " if code == category else "") + label, f"g:l:1:{code}") for label, code in GUIDE_FILTERS]
        text = ("📘 <b>Qo‘llanmalar</b>" + (f" — «{E(query)}»" if query else "") +
                "\n\nBoshlang‘ich maslahatlar, shahar hayoti va rasmli missiya yechimlari." +
                ("" if data["items"] else "\n\nHech narsa topilmadi."))
        await self._show(chat_id, message_id, text, kb([
            *rows, pager_row(page, data["pages"], "g:l", f":{category}" if category else ""),
            filters[:2], filters[2:], [btn("🔍 Qidirish", "q:guides")], back()]))

    async def _guide(self, chat_id: int, message_id: int | None, guide_id: str, user: dict[str, Any]) -> None:
        item = await self.api.guide(guide_id)
        await self.api.event(user["id"], "view_item", "guide", guide_id)
        lines = [f"📘 <b>{E(item['title'])}</b>", f"<i>{E(item['category_label'])}</i>"]
        if item.get("description"):
            lines.append(E(item["description"]))
        for number, step in enumerate(item.get("steps") or [], start=1):
            title = f"<b>{E(step['title'])}</b>\n" if step.get("title") else ""
            lines.append(f"{number}. {title}{E(step.get('text') or '')}")
        is_fav = await self._is_favorite(user["id"], "guide", guide_id)
        await self._show(chat_id, message_id, clip("\n\n".join(lines), 4000), kb([
            [self._fav_btn("guide", guide_id, is_fav)],
            [b for b in (url_btn("🖼 Rasmli qo‘llanma saytda", item.get("page_url")),) if b],
            back("g:l:1", "⬅️ Qo‘llanmalar")]))

    async def _videos(self, chat_id: int, message_id: int | None, page: int, user: dict[str, Any],
                      query: str | None = None) -> None:
        data = await self.api.videos(page, query)
        if page == 1 and not query:
            await self.api.event(user["id"], "open_section", "videos")
        rows = [[btn("🎬 " + clip(item["title"], 40), "v:i:" + item["youtube_id"])] for item in data["items"]]
        text = ("🎬 <b>Videoqo‘llanmalar</b>" + (f" — «{E(query)}»" if query else "") +
                "\n\nnteuzb jamoasining o‘zbekcha videolari, rasmiy videolar va missiya yechimlari." +
                ("" if data["items"] else "\n\nHech narsa topilmadi."))
        await self._show(chat_id, message_id, text, kb([*rows, pager_row(page, data["pages"], "v:l"),
                                                        [btn("🔍 Qidirish", "q:videos")], back()]))

    async def _video(self, chat_id: int, message_id: int | None, youtube_id: str, user: dict[str, Any]) -> None:
        data = await self.api.videos(1)
        pages, items = data["pages"], list(data["items"])
        for page in range(2, min(pages, 10) + 1):
            items += (await self.api.videos(page))["items"]
        item = next((video for video in items if video["youtube_id"] == youtube_id), None)
        if item is None:
            raise BackendError(404)
        await self.api.event(user["id"], "view_item", "video", item["id"])
        is_fav = await self._is_favorite(user["id"], "video", item["youtube_id"])
        text = f"🎬 <b>{E(item['title'])}</b>\n<i>{E(item['category_label'])}</i>\n\n{E(item['description'])}"
        await self._show(chat_id, message_id, clip(text, 1024), kb([
            [url_btn("▶️ YouTube’da ko‘rish", item["url"])], [self._fav_btn("video", item["youtube_id"], is_fav)],
            back("v:l:1", "⬅️ Videolar")]), photo=item.get("thumbnail"))

    # ----- game, favourites, settings ------------------------------------------------------------
    async def _game(self, chat_id: int, message_id: int | None, user: dict[str, Any]) -> None:
        data = await self.api.game()
        await self.api.event(user["id"], "open_section", "game")
        lines = ["🎮 <b>Neverness to Everness</b>",
                 f"Joriy versiya: <b>{E(data['version'] or 'noma’lum')}</b>"]
        if data["active_banners"]:
            lines.append("\n<b>Faol bannerlar va tadbirlar</b> (Toshkent vaqti):")
            for banner in data["active_banners"][:8]:
                lines.append(f"• <b>{E(banner['title'])}</b> — {fmt_date(banner['end'])} gacha\n  {E(banner.get('description') or '')}")
        else:
            lines.append("\nHozir faol banner haqida ma’lumot yo‘q.")
        await self._show(chat_id, message_id, "\n".join(lines), kb([
            [b for b in (url_btn("🌐 Rasmiy sayt", "https://nte.perfectworld.com/en/"),
                         url_btn("📥 Yuklab olish", self.site_url + "/yuklash.html")) if b], back()]))

    async def _is_favorite(self, telegram_id: int, item_type: str, item_id: str) -> bool:
        try:
            items = (await self.api.favorites(telegram_id, item_type))["items"]
        except BackendError:
            return False
        return any(item["item_id"] == item_id for item in items)

    def _fav_btn(self, item_type: str, item_id: str, is_fav: bool) -> dict[str, Any]:
        return btn("💔 Sevimlilardan olib tashlash" if is_fav else "⭐ Sevimlilarga qo‘shish", f"f:{item_type}:{item_id}")

    async def _toggle_favorite(self, chat_id: int, message_id: int | None, item_type: str, item_id: str,
                               user: dict[str, Any]) -> str:
        if item_type not in FAV_TYPES:
            return "Bu tugma eskirgan."
        if await self._is_favorite(user["id"], item_type, item_id):
            await self.api.remove_favorite(user["id"], item_type, item_id)
            result = "Sevimlilardan olib tashlandi"
        else:
            title = await self._title_for(item_type, item_id)
            await self.api.add_favorite(user["id"], item_type, item_id, title)
            result = "⭐ Sevimlilarga qo‘shildi"
        await self._route(FAV_TYPES[item_type][1] + item_id, chat_id, None if item_type in ("character", "arc", "video", "news")
                          else message_id, user)
        return result

    async def _title_for(self, item_type: str, item_id: str) -> str:
        if item_type == "news":
            return (await self.api.news_item(item_id))["title"]
        if item_type == "character":
            return (await self.api.character(item_id))["name"]
        if item_type == "arc":
            return (await self.api.arc(item_id))["name"]
        if item_type == "guide":
            return (await self.api.guide(item_id))["title"]
        videos = (await self.api.videos(1, None))["items"]
        return next((v["title"] for v in videos if v["youtube_id"] == item_id), "Video")

    async def _favorites(self, chat_id: int, message_id: int | None, user: dict[str, Any]) -> None:
        items = (await self.api.favorites(user["id"]))["items"]
        await self.api.event(user["id"], "open_section", "favorites")
        rows = []
        for item in items[:30]:
            icon, prefix = FAV_TYPES.get(item["item_type"], ("•", ""))
            data = prefix + item["item_id"]
            if prefix and len(data.encode()) <= 64:
                rows.append([btn(f"{icon} {clip(item['title'], 40)}", data)])
        text = ("⭐ <b>Sevimlilar</b>\n\nSaqlanganlar bot va Mini App’da bir xil ko‘rinadi." if items else
                "⭐ <b>Sevimlilar</b>\n\nHozircha bo‘sh. Yangilik, personaj, Arc, qo‘llanma yoki video sahifasida "
                "«⭐ Sevimlilarga qo‘shish» tugmasini bosing.")
        await self._show(chat_id, message_id, text, kb([*rows, back()]))

    async def _settings(self, chat_id: int, message_id: int | None, user: dict[str, Any]) -> None:
        prefs = await self.api.preferences(user["id"])
        rows = [[btn(("✅ " if prefs[key] else "❌ ") + label, f"s:t:{key}")] for key, label in PREF_LABELS.items()]
        text = ("🔔 <b>Bildirishnomalar</b>\n\nQaysi xabarlarni olishni tanlang. Tugmani bossangiz, holati o‘zgaradi.\n"
                "Bir xil xabar ikki marta yuborilmaydi.")
        await self._show(chat_id, message_id, text, kb([*rows, back()]))

    async def _toggle_pref(self, chat_id: int, message_id: int | None, key: str, user: dict[str, Any]) -> str:
        if key not in PREF_LABELS:
            return "Bu tugma eskirgan."
        current = await self.api.preferences(user["id"])
        updated = await self.api.preferences(user["id"], {key: not current[key]})
        await self._settings(chat_id, message_id, user)
        return f"{PREF_LABELS[key]}: {'yoqildi' if updated[key] else 'o‘chirildi'}"

    async def _profile(self, chat_id: int, message_id: int | None, user: dict[str, Any]) -> None:
        profile = await self.api.profile(user["id"])
        name = " ".join(filter(None, [profile.get("first_name"), profile.get("last_name")])) or "—"
        text = ("⚙️ <b>Sozlamalar va profil</b>\n\n"
                f"<b>Ism:</b> {E(name)}\n<b>Telegram:</b> {('@' + E(profile['username'])) if profile.get('username') else '—'}\n"
                f"<b>Ro‘yxatdan o‘tgan:</b> {fmt_date(profile['registered_at'])}\n"
                f"<b>Sevimlilar:</b> {profile['favorites_count']} ta\n\n"
                "Hisobingizni o‘chirish uchun Mini App → Profil bo‘limidan foydalaning.")
        rows = [[btn("🔔 Bildirishnomalar", "s:v"), btn("⭐ Sevimlilar", "fav")], [btn("✍️ Fikr yoki xato yuborish", "fb")]]
        if self.mini_app_url:
            rows.append([{"text": "📱 Mini App", "web_app": {"url": self.mini_app_url}}])
        await self._show(chat_id, message_id, text, kb([*rows, back()]))

    async def _help(self, chat_id: int, message_id: int | None) -> None:
        commands = "\n".join(f"/{name} — {description}" for name, description in COMMANDS)
        text = ("❓ <b>Yordam</b>\n\n" + commands +
                "\n\nIstalgan vaqtda personaj, Arc yoki qo‘llanma nomini yozsangiz, bot uni qidiradi.\n"
                "Promokodlar faqat nteuzb jamoasi tekshirgan manbalardan olinadi. Mukofot va muddat manbada bo‘lmasa, "
                "biz ularni taxmin qilmaymiz.\n\nSayt: nteuzb.kassiyaderoman.workers.dev · Jamoa chati: @nteuzbchat")
        await self._show(chat_id, message_id, text, kb([[btn("✍️ Fikr yuborish", "fb")], back()]))

    async def _ask_feedback(self, chat_id: int, message_id: int | None) -> None:
        self.states[chat_id] = ("feedback", time.monotonic() + 600)
        await self.tg.send_message(chat_id, "✍️ Fikringizni yoki topgan xatoingizni bitta xabarda yozing (5–2000 belgi).\n"
                                            "Bekor qilish: /cancel")

    async def _save_feedback(self, chat_id: int, user: dict[str, Any], text: str) -> None:
        if not 5 <= len(text) <= 2000:
            await self.tg.send_message(chat_id, "Xabar 5 dan 2000 belgigacha bo‘lishi kerak. Qayta yozing yoki /cancel.")
            return
        self.states.pop(chat_id, None)
        try:
            await self.api.feedback(user["id"], text)
        except BackendError as error:
            message = "Bir soatda 5 tadan ortiq xabar yuborib bo‘lmaydi." if error.status == 429 else ERROR_TEXT
            await self.tg.send_message(chat_id, message, reply_markup=kb([back()]))
            return
        await self.tg.send_message(chat_id, "✅ Rahmat! Xabaringiz jamoaga yetkazildi.", reply_markup=kb([back()]))

    # ----- search ------------------------------------------------------------------------------------
    async def _search_section(self, chat_id: int, section: str, text: str) -> None:
        query = text[:80]
        user = {"id": chat_id}
        handlers = {"news": lambda: self._news_list(chat_id, None, 1, "", user, query),
                    "characters": lambda: self._characters(chat_id, None, 1, "", user, query),
                    "arcs": lambda: self._arcs(chat_id, None, 1, "", user, query),
                    "guides": lambda: self._guides(chat_id, None, 1, "", user, query),
                    "videos": lambda: self._videos(chat_id, None, 1, user, query)}
        try:
            await handlers.get(section, lambda: self._global_search(chat_id, query))()
        except BackendError:
            await self.tg.send_message(chat_id, ERROR_TEXT, reply_markup=kb([back()]))

    async def _global_search(self, chat_id: int, text: str) -> None:
        query = text[:80]
        if len(query) < 2:
            await self.tg.send_message(chat_id, "Qidirish uchun kamida 2 ta harf yozing.", reply_markup=self._menu_markup())
            return
        try:
            found = (await self.api.search(query, 4))["results"]
        except BackendError:
            await self.tg.send_message(chat_id, ERROR_TEXT, reply_markup=kb([back()]))
            return
        rows = [[{"text": f"🎁 {p['code']}", "copy_text": {"text": p["code"]}}] for p in found.get("promocodes", [])]
        rows += [[btn("🧑‍🎤 " + c["name"], "c:i:" + c["id"])] for c in found.get("characters", [])]
        rows += [[btn("🗡 " + a["name"], "a:i:" + a["id"])] for a in found.get("arcs", [])]
        rows += [[btn("📘 " + clip(g["title"], 40), "g:i:" + g["id"])] for g in found.get("guides", [])
                 if len(("g:i:" + g["id"]).encode()) <= 64]
        rows += [[btn("📰 " + clip(n["title"], 40), "n:i:" + n["id"])] for n in found.get("news", [])]
        text_out = (f"🔍 «{E(query)}» bo‘yicha natijalar:" if rows else
                    f"🔍 «{E(query)}» bo‘yicha hech narsa topilmadi. Nomning inglizcha yozilishini sinab ko‘ring.")
        await self.tg.send_message(chat_id, text_out, reply_markup=kb([*rows, back()]))

    # ----- inline mode: "@NTEUZB_assistant_bot adler" in any chat --------------------------------------
    def _share_button(self, payload: str, text: str = "📱 Botda ochish") -> list[dict[str, Any]]:
        if not PAYLOAD_RE.match(payload):
            return []
        return [{"text": text, "url": f"https://t.me/{self.bot_username}?start={payload}"}]

    def _article(self, result_id: str, title: str, description: str, body: str, *, thumb: str | None = None,
                 preview: str | None = None, buttons: list[list[dict[str, Any]]] | None = None) -> dict[str, Any]:
        content: dict[str, Any] = {"message_text": clip(body, 4096), "parse_mode": "HTML"}
        if preview and preview.startswith("https://"):
            content["link_preview_options"] = {"url": preview, "prefer_large_media": True, "show_above_text": True}
        else:
            content["link_preview_options"] = {"is_disabled": True}
        result: dict[str, Any] = {"type": "article", "id": result_id[:64], "title": clip(title, 120),
                                  "description": clip(description, 200), "input_message_content": content}
        if thumb and thumb.startswith("https://"):
            result["thumbnail_url"] = thumb
        rows = [row for row in (buttons or []) if row]
        if rows:
            result["reply_markup"] = {"inline_keyboard": rows}
        return result

    def _promo_article(self, item: dict[str, Any]) -> dict[str, Any]:
        expiry = f"{fmt_date(item['expiry'])} gacha" if item.get("expiry") else "muddati ko‘rsatilmagan"
        body = (f"🎁 <b>Neverness to Everness promokodi</b>\n\n<code>{E(item['code'])}</code>\n{expiry}\n\n"
                "O‘yinda: <i>Sozlamalar → Promokod</i>. Kodni bosib nusxalang.")
        return self._article("p:" + item["code"], f"🎁 {item['code']}", f"Promokod · {expiry}", body,
                             buttons=[self._share_button("codes", "🎁 Barcha promokodlar")])

    async def _inline_results(self, query: str) -> list[dict[str, Any]]:
        if len(query) < 2:  # empty query: active codes first, then a few characters
            codes = (await self.api.promocodes("active"))["items"][:10]
            characters = (await self.api.characters(1))["items"][:8]
            groups = {"promocodes": codes, "characters": characters, "arcs": [], "guides": [], "news": []}
        else:
            groups = (await self.api.search(query, 5))["results"]
        results = [self._promo_article(item) for item in groups.get("promocodes", [])]
        for c in groups.get("characters", []):
            meta = " · ".join(x for x in (f"{c['rank']} daraja" if c.get("rank") else "", c.get("element") or "") if x)
            body = f"🧑‍🎤 <b>{E(c['name'])}</b>\n{E(meta)}\n\nProfil, jihozlash va Arc tavsiyalari — Akane Rin botida."
            card = self._card("character", c["id"]) if c.get("image") else None
            results.append(self._article("c:" + c["id"], c["name"], meta or "Personaj", body, thumb=card,
                                         preview=card, buttons=[self._share_button("c_" + c["id"])]))
        for a in groups.get("arcs", []):
            meta = " · ".join(x for x in (f"{a['rank']} daraja" if a.get("rank") else "", a.get("arc_type") or "") if x)
            body = f"🗡 <b>{E(a['name'])}</b>\n{E(meta)}\n\nKimga mos va xususiyatlari — Akane Rin botida."
            results.append(self._article("a:" + a["id"], "🗡 " + a["name"], meta or "Arc", body, thumb=a.get("image"),
                                         buttons=[self._share_button("a_" + a["id"])]))
        for g in groups.get("guides", []):
            body = f"📘 <b>{E(g['title'])}</b>\n\n{E(clip(g.get('description') or '', 300))}"
            results.append(self._article("g:" + g["id"], "📘 " + g["title"], g.get("category_label") or "Qo‘llanma", body,
                                         thumb=g.get("image"), buttons=[self._share_button("g_" + g["id"])]))
        for n in groups.get("news", []):
            body = f"📰 <b>{E(n['title'])}</b>\n<i>{fmt_date(n['date'])}</i>\n\n{E(clip(n.get('description') or '', 300))}"
            results.append(self._article("n:" + n["id"], "📰 " + n["title"], fmt_date(n["date"]), body, thumb=n.get("image"),
                                         preview=n.get("image"), buttons=[[url_btn("🔗 Manba", n.get("url"))] if url_btn(
                                             "x", n.get("url")) else [], self._share_button("n_" + n["id"])]))
        return results[:50]

    async def _on_inline_query(self, query: dict[str, Any]) -> None:
        user, text = query.get("from") or {}, (query.get("query") or "").strip()[:80]
        if not user.get("id") or not self.throttle.allow(user["id"]):
            return
        try:
            results = await self._inline_results(text)
        except BackendError:
            results = []
        extra: dict[str, Any] = {"cache_time": 300}
        if self.mini_app_url:
            extra["button"] = {"text": "📱 Mini App’ni ochish", "web_app": {"url": self.mini_app_url}}
        if not results and text:
            extra["button"] = {"text": f"«{clip(text, 30)}» topilmadi — botni ochish", "start_parameter": "search"}
        await self.tg.answer_inline_query(query["id"], results, **extra)

    # ----- /admin: admin menu inside the bot ---------------------------------------------------------
    async def _admin(self, chat_id: int, message: dict[str, Any], text: str) -> None:
        """/admin -> admin menu (linked accounts); /admin <password> or /admin <login> <password> links first;
        /admin uzish -> unlink. A message with a password is deleted at once so it does not stay in the chat."""
        args = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""
        user_id = message["from"]["id"]
        if args.lower() in ("uzish", "chiqish", "logout"):
            await self.api.admin_link(user_id, action="unlink")
            self.admin_drafts.pop(chat_id, None)
            await self.tg.send_message(chat_id, "🔓 Telegram hisobingiz admin paneldan uzildi.")
            return
        username = password = None
        if args:
            try:
                await self.tg.delete_message(chat_id, message["message_id"])
            except TelegramError:
                pass
            parts = args.split(maxsplit=1)
            username, password = (parts[0], parts[1]) if len(parts) == 2 else (None, parts[0])
        await self._admin_menu(chat_id, None, user_id, username=username, password=password)

    async def _admin_menu(self, chat_id: int, message_id: int | None, user_id: int, *, username: str | None = None,
                          password: str | None = None) -> None:
        try:
            link = await self.api.admin_link(user_id, username=username, password=password)
            menu = await self.api.admin_action(user_id, "menu")
        except BackendError as error:
            replies = {
                401: "❌ Parol noto‘g‘ri. Xabaringiz o‘chirildi, qayta urinib ko‘ring: <code>/admin parol</code>",
                404: "🔐 <b>Admin menyu</b>\n\nBirinchi marta kirish uchun botga yozing:\n<code>/admin parol</code>\n"
                     "(parol — saytning admin paroli). Parolli xabar darhol o‘chiriladi. Keyin shunchaki /admin yozasiz.",
                429: "⏳ Juda ko‘p urinish. 15 daqiqadan keyin qayta urinib ko‘ring.",
            }
            await self.tg.send_message(chat_id, replies.get(error.status, ERROR_TEXT))
            return
        stats = menu["stats"]
        text = (f"🛠 <b>Admin menyu</b> · {E(menu['role_label'])}\n\n"
                f"👥 Foydalanuvchilar: <b>{stats['users']}</b> (7 kunda yangi: {stats['new_7d']}, faol: {stats['active_7d']})\n"
                f"💬 Guruhlar: <b>{stats['groups']}</b>\n"
                f"🎁 Faol promokodlar: <b>{stats['promos_active']}</b>\n"
                f"✉️ Yangi fikrlar: <b>{stats['feedback_new']}</b> · Navbatdagi xabarlar: {stats['notifications_pending']}\n\n"
                "Kerakli amalni tanlang:")
        parts = urlsplit(link["url"])
        panel = f"{parts.scheme}://{parts.netloc}/admin-panel/"
        rows = []
        if menu["can"]["content"]:
            rows.append([btn("➕ Promokod qo‘shish", "adm:promo")])
        if menu["can"]["broadcast"]:
            rows.append([btn("📢 Hammaga xabar yuborish", "adm:bc")])
        rows.append([btn("🔄 Statistikani yangilash", "adm:menu")])
        rows.append([{"text": "🖥 To‘liq admin panel", "web_app": {"url": panel}}])
        rows.append([{"text": "🌐 Brauzerda ochish", "url": link["url"]}, btn("🔓 Uzish", "adm:unlink")])
        await self._show(chat_id, message_id, text, {"inline_keyboard": rows})

    async def _admin_callback(self, chat_id: int, message_id: int | None, user: dict[str, Any], parts: list[str]) -> str | None:
        action = parts[0] if parts else "menu"
        user_id = user["id"]
        if action == "menu":
            await self._admin_menu(chat_id, message_id, user_id)
        elif action == "unlink":
            await self.api.admin_link(user_id, action="unlink")
            self.admin_drafts.pop(chat_id, None)
            await self._show(chat_id, message_id, "🔓 Telegram hisobingiz admin paneldan uzildi.", None)
        elif action == "cancel":
            self.states.pop(chat_id, None)
            self.admin_drafts.pop(chat_id, None)
            await self._show(chat_id, message_id, "Bekor qilindi.", kb([[btn("🛠 Admin menyu", "adm:menu")]]))
        elif action == "promo":
            self.admin_drafts[chat_id] = {}
            self.states[chat_id] = ("adm:promo:code", time.monotonic() + 900)
            await self.tg.send_message(chat_id, "➕ <b>Yangi promokod</b> (1/3)\n\nKodni yozing, masalan: <code>COMEBACK</code>",
                                       reply_markup=kb([[btn("❌ Bekor qilish", "adm:cancel")]]))
        elif action == "skip" and self._state(chat_id) == "adm:promo:expiry":
            await self._admin_promo_confirm(chat_id)
        elif action == "bc":
            self.admin_drafts[chat_id] = {}
            self.states[chat_id] = ("adm:bc:text", time.monotonic() + 900)
            await self.tg.send_message(chat_id, "📢 <b>Hammaga xabar</b>\n\nXabar matnini yozing. Birinchi qator — sarlavha "
                                                "(qalin bo‘ladi), qolgani — matn.",
                                       reply_markup=kb([[btn("❌ Bekor qilish", "adm:cancel")]]))
        elif action == "ok":
            return await self._admin_submit(chat_id, message_id, user_id, parts[1] if len(parts) > 1 else "")
        else:
            return "Bu tugma eskirgan. /admin ni yozing."
        return None

    async def _admin_step(self, chat_id: int, user: dict[str, Any], state: str, text: str) -> None:
        draft = self.admin_drafts.setdefault(chat_id, {})
        cancel = [btn("❌ Bekor qilish", "adm:cancel")]
        if state == "adm:promo:code":
            code = text.strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{3,40}", code):
                await self.tg.send_message(chat_id, "Kod faqat lotin harf, raqam, - yoki _ dan iborat bo‘lsin (3–40 belgi). "
                                                    "Qayta yozing.", reply_markup=kb([cancel]))
                return
            draft["code"] = code
            self.states[chat_id] = ("adm:promo:url", time.monotonic() + 900)
            await self.tg.send_message(chat_id, f"➕ <b>{E(code)}</b> (2/3)\n\nManba havolasini yuboring — kod e’lon qilingan joy "
                                                "(rasmiy kanal, post). <code>https://</code> bilan boshlansin.",
                                       reply_markup=kb([cancel]), link_preview_options={"is_disabled": True})
        elif state == "adm:promo:url":
            url = text.strip()
            if not url.startswith("https://") or " " in url:
                await self.tg.send_message(chat_id, "Havola <code>https://</code> bilan boshlanishi kerak. Qayta yuboring.",
                                           reply_markup=kb([cancel]))
                return
            draft["url"] = url
            self.states[chat_id] = ("adm:promo:expiry", time.monotonic() + 900)
            await self.tg.send_message(chat_id, "➕ (3/3) Kod qachongacha amal qiladi? Sanani <code>2026-12-31</code> ko‘rinishida "
                                                "yozing yoki o‘tkazib yuboring.",
                                       reply_markup=kb([[btn("⏭ Muddati noma’lum", "adm:skip")], cancel]))
        elif state == "adm:promo:expiry":
            day = text.strip()
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                await self.tg.send_message(chat_id, "Sana <code>YYYY-MM-DD</code> ko‘rinishida bo‘lsin, masalan <code>2026-12-31</code>.",
                                           reply_markup=kb([[btn("⏭ Muddati noma’lum", "adm:skip")], cancel]))
                return
            draft["expiry"] = day
            await self._admin_promo_confirm(chat_id)
        elif state == "adm:bc:text":
            try:
                preview = await self.api.admin_action(user["id"], "broadcast_preview", text=text)
            except BackendError as error:
                await self.tg.send_message(chat_id, error.message or ERROR_TEXT, reply_markup=kb([cancel]))
                return
            draft["text"] = text
            self.states[chat_id] = ("adm:bc:confirm", time.monotonic() + 900)
            body = f"\n\n{E(preview['body'])}" if preview["body"] else ""
            await self.tg.send_message(
                chat_id, f"📢 <b>Ko‘rinishi:</b>\n\n<b>{E(preview['title'])}</b>{body}\n\n"
                         f"👥 <b>{preview['recipients']}</b> kishiga yuboriladi. Tasdiqlaysizmi?",
                reply_markup=kb([[btn("✅ Yuborish", "adm:ok:bc")], cancel]))
        else:
            await self.tg.send_message(chat_id, "Pastdagi tugmalardan birini bosing.", reply_markup=kb([cancel]))

    async def _admin_promo_confirm(self, chat_id: int) -> None:
        draft = self.admin_drafts.get(chat_id) or {}
        self.states[chat_id] = ("adm:promo:confirm", time.monotonic() + 900)
        expiry = draft.get("expiry") or "ko‘rsatilmagan"
        await self.tg.send_message(
            chat_id, f"➕ <b>Tekshiring:</b>\n\nKod: <code>{E(draft.get('code', ''))}</code>\nManba: {E(draft.get('url', ''))}\n"
                     f"Muddati: {E(expiry)}\n\nQo‘shilgach sayt, bot va Mini App’da chiqadi, obunachilar va guruhlarga "
                     "e’lon qilinadi.",
            reply_markup=kb([[btn("✅ Qo‘shish", "adm:ok:promo")], [btn("❌ Bekor qilish", "adm:cancel")]]),
            link_preview_options={"is_disabled": True})

    async def _admin_submit(self, chat_id: int, message_id: int | None, user_id: int, what: str) -> str | None:
        draft = self.admin_drafts.get(chat_id) or {}
        expected = {"promo": "adm:promo:confirm", "bc": "adm:bc:confirm"}.get(what)
        if expected is None or self._state(chat_id) != expected:
            return "Bu tugma eskirgan. /admin ni yozing."
        self.states.pop(chat_id, None)  # a double tap cannot submit twice
        self.admin_drafts.pop(chat_id, None)
        back_btn = kb([[btn("🛠 Admin menyu", "adm:menu")]])
        try:
            if what == "promo":
                result = await self.api.admin_action(user_id, "promo_create", code=draft.get("code"), url=draft.get("url"),
                                                     expiry=draft.get("expiry"))
                await self._show(chat_id, message_id, f"✅ <code>{E(result['code'])}</code> qo‘shildi. Sayt, bot va Mini App’da "
                                                      "ko‘rinadi; obunachilar va guruhlarga e’lon yuboriladi.", back_btn)
            else:
                result = await self.api.admin_action(user_id, "broadcast_send", text=draft.get("text"))
                await self._show(chat_id, message_id, f"✅ Xabar navbatga qo‘yildi: <b>{result['recipients']}</b> kishiga "
                                                      "bir necha daqiqada yetib boradi.", back_btn)
        except BackendError as error:
            messages = {403: "Bu amal uchun huquqingiz yetarli emas.", 404: "Admin ulanishi bekor bo‘lgan. /admin parol yuboring.",
                        409: "Bu promokod allaqachon bor."}
            await self._show(chat_id, message_id, "❌ " + (messages.get(error.status) or error.message or ERROR_TEXT), back_btn)
        return None

    # ----- groups ---------------------------------------------------------------------------------------
    async def _on_membership(self, update: dict[str, Any]) -> None:
        chat = update.get("chat") or {}
        if chat.get("type") not in ("group", "supergroup"):
            return
        status = (update.get("new_chat_member") or {}).get("status")
        active = status in ("member", "administrator")
        added_by = (update.get("from") or {}).get("id")
        await self.api.report_group(chat, active, added_by if active else None)
        if active and (update.get("old_chat_member") or {}).get("status") in ("left", "kicked", None):
            await self.tg.send_message(chat["id"], GROUP_WELCOME.format(bot=E(self.bot_username)),
                                       reply_markup=kb([[{"text": "📱 Botni ochish", "url": f"https://t.me/{self.bot_username}"}]]))

    async def _on_group_message(self, message: dict[str, Any]) -> None:
        text = (message.get("text") or "").strip()
        chat = message["chat"]
        kind, args = None, ""
        reply_to = message.get("reply_to_message") or {}
        if text and not text.startswith("/") and (reply_to.get("from") or {}).get("username", "").lower() == self.bot_username.lower():
            # an answer to the bot's "write the name as a reply" prompt (Telegram delivers replies to the bot in groups)
            prompt = (reply_to.get("text") or "").split("\n", 1)[0]
            kind = next((k for k, p in GROUP_PROMPTS.items() if prompt == p.split("\n", 1)[0]), None)
            args = text
        elif text.startswith("/"):
            head, _, args = text.partition(" ")
            command, _, target = head[1:].partition("@")
            if target and target.lower() != self.bot_username.lower():
                return  # a command for another bot
            kind = GROUP_COMMANDS.get(command.lower())
        if kind is None or not self.group_throttle.allow(chat["id"]):
            return  # privacy mode: plain chatter is never processed
        try:
            await self.api.report_group(chat, True)
        except BackendError:
            pass
        reply = {"message_id": message["message_id"], "allow_sending_without_reply": True}
        query = args.strip()[:60]
        if kind in ("character", "arc") and len(query) < 2:
            text_out, markup = await self._picker("c" if kind == "character" else "a", 1)
            await self.tg.send_message(chat["id"], text_out, reply_markup=markup, reply_parameters=reply)
            return
        if kind in GROUP_PROMPTS and len(query) < 2:
            await self.tg.send_message(chat["id"], GROUP_PROMPTS[kind], reply_parameters=reply,
                                       reply_markup={"force_reply": True, "selective": True,
                                                     "input_field_placeholder": "Masalan: Adler"})
            return
        try:
            text_out, markup, image = await GROUP_BUILDERS[kind](self, query)
        except BackendError as error:
            text_out, markup, image = (NOT_FOUND_TEXT if error.status == 404 else ERROR_TEXT), None, None
        await self._send_card(chat["id"], text_out, markup, image, reply)

    async def _send_card(self, chat_id: int, text: str, markup: Any, image: str | None, reply: dict[str, Any] | None) -> None:
        if image and image.startswith("https://") and len(text) <= 1024:
            try:
                await self.tg.send_photo(chat_id, image, text, reply_markup=markup, reply_parameters=reply)
                return
            except TelegramError as error:  # picture unavailable: fall back to text
                log.info("Group photo failed, sending text: %s", error)
        await self.tg.send_message(chat_id, clip(text, 4096), reply_markup=markup, reply_parameters=reply)

    async def _picker(self, kind: str, page: int) -> tuple[str, dict[str, Any]]:
        """All characters or arcs as buttons (3 per row), paged; a tap sends that card (callback gk:<kind>:<id>)."""
        if kind not in PICKER_TITLES or page < 1:
            raise ValueError(kind)
        fetch = self.api.characters if kind == "c" else self.api.arcs
        data = await fetch(page, per_page=PICKER_PAGE)
        items = data["items"]
        buttons = [btn(clip(item["name"], 24), f"gk:{kind}:{item['id']}") for item in items
                   if len(f"gk:{kind}:{item['id']}".encode()) <= 64]
        rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
        pages = max(1, -(-int(data.get("total") or len(items)) // PICKER_PAGE))
        if pages > 1:
            nav = []
            if page > 1:
                nav.append(btn("◀️", f"gl:{kind}:{page - 1}"))
            nav.append(btn(f"{page}/{pages}", "noop"))
            if page < pages:
                nav.append(btn("▶️", f"gl:{kind}:{page + 1}"))
            rows.append(nav)
        return PICKER_TITLES[kind], kb(rows)

    async def _picked(self, chat_id: int, message_id: int | None, kind: str, item_id: str) -> None:
        if kind not in PICKER_TITLES or not item_id:
            raise ValueError(kind)
        text_out, markup, image = await (self._character_card(item_id) if kind == "c" else self._arc_card(item_id))
        reply = {"message_id": message_id, "allow_sending_without_reply": True} if message_id else None
        await self._send_card(chat_id, text_out, markup, image, reply)

    def _card(self, kind: str, item_id: str) -> str:
        """Portrait JPEG made by the API (wide splash art cropped around the character)."""
        return f"{self.media_base}/api/v1/media/{kind}/{quote(item_id, safe='')}.jpg?v=3"  # v: new picture versions (Telegram caches photos by URL)

    # Each builder returns (html text, reply markup or None, image url for the preview or None).
    def _deep(self, payload: str) -> str:
        return f"https://t.me/{self.bot_username}?start={payload}" if PAYLOAD_RE.match(payload) else \
            f"https://t.me/{self.bot_username}"

    def _link(self, payload: str, label: str) -> str:
        return f"<a href=\"{E(self._deep(payload))}\">{E(label)}</a>"

    async def _g_codes(self, _: str) -> tuple[str, Any, None]:
        items = (await self.api.promocodes("active"))["items"][:10]
        lines = ["🎁 <b>Faol promokodlar</b>\n"]
        for item in items:
            expiry = f" — {fmt_date(item['expiry'])} gacha" if item.get("expiry") else ""
            lines.append(f"<code>{E(item['code'])}</code>{expiry}")
        lines.append("\nKodni bosib nusxalang. O‘yinda: <i>Sozlamalar → Promokod</i>." if items else
                     "Hozircha faol promokod yo‘q. Yangisi chiqsa, shu yerga e’lon qilaman.")
        return "\n".join(lines), kb([[{"text": "🎁 Botda ochish", "url": self._deep("codes")}]]), None

    async def _g_news(self, _: str) -> tuple[str, Any, Any]:
        items = (await self.api.news(1))["items"][:4]
        lines = ["📰 <b>So‘nggi yangiliklar</b>\n"]
        for item in items:
            title = E(clip(item["title"], 120))
            link = item.get("url") or ""
            lines.append((f"• <a href=\"{E(link)}\">{title}</a>" if link.startswith("https://") else f"• {title}")
                         + f" <i>({fmt_date(item['date'])})</i>")
        return "\n".join(lines), kb([[{"text": "📰 Botda ko‘proq", "url": f"https://t.me/{self.bot_username}"}]]), None

    async def _g_character(self, query: str) -> tuple[str, Any, Any]:
        items = (await self.api.characters(1, query))["items"]
        if not items:
            return (f"«{E(query)}» nomli personaj topilmadi.\nArc bo‘lsa: <code>/arc {E(query)}</code> · "
                    f"hamma joydan: <code>/qidir {E(query)}</code>"), None, None
        best = next((i for i in items if i["name"].lower() == query.lower()), items[0])
        others = [i["name"] for i in items if i["id"] != best["id"]][:5]
        return await self._character_card(best["id"], others)

    async def _character_card(self, character_id: str, others: list[str] | None = None) -> tuple[str, Any, Any]:
        item = await self.api.character(character_id)
        profile = item.get("profile") or {}
        lines = [f"🧑‍🎤 <b>{E(item['name'])}</b>" + (f" — {E(profile['subtitle'])}" if profile.get("subtitle") else "")]
        facts = [("Daraja", item.get("rank")), ("Element", item.get("element")), ("Roli", profile.get("role")),
                 ("Zarar turi", profile.get("damage_type"))]
        lines += [f"<b>{label}:</b> {E(value)}" for label, value in facts if value]
        build = [pair for pair in profile.get("build") or [] if has_value(pair["value"])]
        if build:
            lines.append("\n⚙️ <b>Jihozlash tavsiyasi</b>")
            lines += [f"• {E(pair['label'])}: {E(clip(pair['value'], 160))}" for pair in build[:5]]
        if others:
            lines.append("\nO‘xshash: " + ", ".join(E(name) for name in others))
        rows = [[{"text": f"📱 {item['name']} — to‘liq profil", "url": self._deep("c_" + item["id"])}]]
        arcs = [{"text": "🗡 " + arc["name"], "url": self._deep("a_" + arc["id"])} for arc in item.get("related_arcs", [])[:2]]
        if arcs:
            rows.append(arcs)
        return clip("\n".join(lines), 1024), kb(rows), self._card("character", item["id"]) if item.get("image") else None

    async def _g_arc(self, query: str) -> tuple[str, Any, Any]:
        items = (await self.api.arcs(1, query))["items"]
        if not items:
            return (f"«{E(query)}» nomli Arc topilmadi.\nPersonaj bo‘lsa: <code>/personaj {E(query)}</code> · "
                    f"hamma joydan: <code>/qidir {E(query)}</code>"), None, None
        best = next((i for i in items if i["name"].lower() == query.lower()), items[0])
        others = [i["name"] for i in items if i["id"] != best["id"]][:5]
        return await self._arc_card(best["id"], others)

    async def _arc_card(self, arc_id: str, others: list[str] | None = None) -> tuple[str, Any, Any]:
        item = await self.api.arc(arc_id)
        lines = [f"🗡 <b>{E(item['name'])}</b>"]
        meta = " · ".join(E(v) for v in ((item.get("rank") or "") and item["rank"] + " daraja", item.get("arc_type")) if v)
        if meta:
            lines.append(meta)
        stats = item.get("stats") or []
        if stats:
            lines.append("\n📊 <b>Ko‘rsatkichlar</b>")
            lines += [f"• {E(pair['label'])}: {E(pair['value'])}" for pair in stats[:4]]
        effects = item.get("effects") or []
        if effects:
            lines.append("\n✨ <b>Effekt</b>")
            lines += [E(clip(effect, 300)) for effect in effects[:2]]
        users = item.get("recommended_for") or []
        if users:
            lines.append("\n🧑‍🎤 <b>Kimga mos:</b> " + ", ".join(E(c["name"]) for c in users[:6]))
        if others:
            lines.append("\nO‘xshash: " + ", ".join(E(name) for name in others))
        rows = [[{"text": f"📱 {item['name']} — batafsil", "url": self._deep("a_" + item["id"])}]]
        chars = [{"text": "🧑‍🎤 " + c["name"], "url": self._deep("c_" + c["id"])} for c in users[:2]]
        if chars:
            rows.append(chars)
        return clip("\n".join(lines), 1024), kb(rows), self._card("arc", item["id"]) if item.get("image") else None

    async def _g_search(self, query: str) -> tuple[str, Any, None]:
        found = (await self.api.search(query, 4))["results"]
        lines = [f"🔍 <b>«{E(query)}» bo‘yicha</b>"]
        sections = [("🎁 Promokodlar", [f"<code>{E(p['code'])}</code>" for p in found.get("promocodes", [])]),
                    ("🧑‍🎤 Personajlar", [self._link("c_" + c["id"], c["name"]) for c in found.get("characters", [])]),
                    ("🗡 Arclar", [self._link("a_" + a["id"], a["name"]) for a in found.get("arcs", [])]),
                    ("📘 Qo‘llanmalar", [self._link("g_" + g["id"], clip(g["title"], 60)) for g in found.get("guides", [])]),
                    ("📰 Yangiliklar", [self._link("n_" + n["id"], clip(n["title"], 60)) for n in found.get("news", [])])]
        for title, entries in sections:
            if entries:
                lines.append(f"\n<b>{title}</b>\n" + "\n".join("• " + entry for entry in entries))
        if len(lines) == 1:
            lines.append("\nHech narsa topilmadi. Nomning inglizcha yozilishini sinab ko‘ring.")
        return "\n".join(lines), None, None

    async def _g_guides(self, query: str) -> tuple[str, Any, None]:
        items = (await self.api.guides(1, None, query or None))["items"][:6]
        lines = ["📘 <b>Qo‘llanmalar</b>" + (f" — «{E(query)}»" if query else "") + "\n"]
        lines += [f"• {self._link('g_' + g['id'], clip(g['title'], 80))}" for g in items]
        if not items:
            lines.append("Hech narsa topilmadi.")
        return "\n".join(lines), kb([[{"text": "📘 Barcha qo‘llanmalar", "url": f"https://t.me/{self.bot_username}"}]]), None

    async def _g_game(self, _: str) -> tuple[str, Any, Any]:
        data = await self.api.game()
        lines = ["🎮 <b>Neverness to Everness</b>", f"Joriy versiya: <b>{E(data['version'] or 'noma’lum')}</b>"]
        banners = data.get("active_banners") or []
        if banners:
            lines.append("\n<b>Faol bannerlar</b> (Toshkent vaqti):")
            lines += [f"• <b>{E(b['title'])}</b> — {fmt_date(b['end'])} gacha" for b in banners[:6]]
        image = next((b.get("image") for b in banners if b.get("image")), None)
        return "\n".join(lines), None, image

    async def _g_help(self, _: str) -> tuple[str, Any, None]:
        return GROUP_WELCOME.format(bot=E(self.bot_username)), \
            kb([[{"text": "📱 Botni ochish", "url": f"https://t.me/{self.bot_username}"}]]), None


GROUP_BUILDERS = {"codes": BotApp._g_codes, "news": BotApp._g_news, "character": BotApp._g_character, "arc": BotApp._g_arc,
                  "search": BotApp._g_search, "guide": BotApp._g_guides, "game": BotApp._g_game, "help": BotApp._g_help}

