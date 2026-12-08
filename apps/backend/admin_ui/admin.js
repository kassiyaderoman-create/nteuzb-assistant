// NTEUZB Admin Control Center. No build step, no third-party code.
// All values are inserted with textContent (never innerHTML) so user-supplied
// data cannot inject markup. The server enforces every permission; the UI only
// hides what the role cannot use.
"use strict";

const API = "/api/v1/admin";
const state = {session: null, view: "dashboard"};
const app = document.getElementById("app");

// ---------- helpers ----------
// replaceChildren() turns null into the text "null"; skip empty slots like h() does.
function put(node, ...children) {
  node.replaceChildren(...children.flat().filter(child => child !== null && child !== undefined && child !== false));
}

function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

const dateParts = new Intl.DateTimeFormat("en-GB", {timeZone: "Asia/Tashkent", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23"});
// Tashkent time as DD.MM.YYYY HH:MM (the uz-UZ locale renders months as "M12" in some browsers)
const fmtDate = (iso) => {
  if (!iso) return "—";
  const p = Object.fromEntries(dateParts.formatToParts(new Date(iso)).map(part => [part.type, part.value]));
  return `${p.day}.${p.month}.${p.year} ${p.hour}:${p.minute}`;
};
const can = (permission) => state.session?.permissions.includes(permission);

class ApiError extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}

async function api(path, {method = "GET", body, raw = false} = {}) {
  const headers = {accept: "application/json"};
  if (body !== undefined) headers["content-type"] = "application/json";
  if (method !== "GET" && state.session) headers["x-csrf-token"] = state.session.csrf_token;
  const response = await fetch(API + path, {method, headers, credentials: "same-origin",
    body: body === undefined ? undefined : JSON.stringify(body)});
  if (raw && response.ok) return response;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && path !== "/login" && path !== "/telegram-webapp") { state.session = null; render(); }
    const error = data.error || {};
    const details = Array.isArray(error.details) ? " (" + error.details.map(d => d.field + ": " + d.message).join("; ") + ")" : "";
    throw new ApiError(response.status, error.code, (error.message || "Xato yuz berdi.") + details);
  }
  return data;
}

function notice(container, kind, text) {
  put(container, h("div", {class: "notice " + kind, role: kind === "error" ? "alert" : "status"}, text));
}

function confirmAction(title, text, okLabel = "Ha, davom etish") {
  const dialog = document.getElementById("confirm-dialog");
  document.getElementById("confirm-title").textContent = title;
  document.getElementById("confirm-text").textContent = text;
  document.getElementById("confirm-ok").textContent = okLabel;
  dialog.returnValue = "";
  dialog.showModal();
  return new Promise(resolve => dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"), {once: true}));
}

async function busy(button, work) {
  button.disabled = true;
  try { return await work(); } finally { button.disabled = false; }
}

function table(columns, rows, empty = "Ma’lumot yo‘q.") {
  if (!rows.length) return h("p", {class: "muted"}, empty);
  return h("div", {class: "table-wrap"}, h("table", {},
    h("thead", {}, h("tr", {}, columns.map(([label]) => h("th", {scope: "col"}, label)))),
    h("tbody", {}, rows.map(row => h("tr", {}, columns.map(([, cell]) => h("td", {}, cell(row))))))));
}

function pager(data, load) {
  if (data.pages <= 1) return null;
  return h("div", {class: "row pager"},
    h("button", {disabled: data.page <= 1, onclick: () => load(data.page - 1)}, "← Oldingi"),
    h("span", {class: "muted"}, `${data.page} / ${data.pages} · jami ${data.total}`),
    h("button", {disabled: data.page >= data.pages, onclick: () => load(data.page + 1)}, "Keyingi →"));
}

function pill(text, kind = "") { return h("span", {class: "pill " + kind}, text); }

// ---------- login ----------
function loginView() {
  const message = h("div");
  const named = h("input", {type: "checkbox", id: "named"});
  const username = h("input", {name: "username", autocomplete: "username", maxlength: 64});
  const userLabel = h("label", {hidden: true}, "Login", username);
  named.addEventListener("change", () => { userLabel.hidden = !named.checked; });
  const password = h("input", {name: "password", type: "password", required: true, autocomplete: "current-password", maxlength: 256});
  const submit = h("button", {class: "primary", type: "submit"}, "Kirish");
  const form = h("form", {class: "card login stack", onsubmit: async (event) => {
    event.preventDefault();
    await busy(submit, async () => {
      try {
        state.session = await api("/login", {method: "POST",
          body: named.checked ? {username: username.value.trim(), password: password.value} : {password: password.value}});
        password.value = "";
        render();
      } catch (error) { notice(message, "error", error.message); }
    });
  }},
    h("div", {class: "brand"}, "nte", h("b", {}, "uzb")),
    h("h1", {}, "Boshqaruv markazi"),
    h("p", {class: "muted"}, "Saytning /admin paroli bilan kiring. Shaxsiy hisob bo‘lsa, login bilan kiring."),
    state.telegramNotice ? h("div", {class: "notice error", role: "alert"}, state.telegramNotice) : null,
    message,
    h("label", {class: "row"}, named, "Shaxsiy admin hisobi bilan kirish"),
    userLabel,
    h("label", {}, "Parol", password),
    submit);
  return form;
}

// ---------- layout ----------
const VIEWS = [
  ["dashboard", "Boshqaruv paneli", "dashboard.view"],
  ["analytics", "Analitika", "analytics.view"],
  ["users", "Foydalanuvchilar", "users.view"],
  ["content", "Kontent", "content.manage"],
  ["broadcasts", "Xabar tarqatish", "broadcast.manage"],
  ["feedback", "Fikr-mulohazalar", "feedback.manage"],
  ["sync", "Sinxronizatsiya", "dashboard.view"],
  ["audit", "Audit jurnali", "audit.view"],
  ["admins", "Adminlar", "admins.manage"],
];

function layout(content) {
  const nav = VIEWS.filter(([, , permission]) => can(permission)).map(([id, label]) =>
    h("button", {"aria-current": state.view === id ? "page" : null, onclick: () => { state.view = id; render(); }}, label));
  const logout = h("button", {class: "ghost", onclick: async () => {
    try { await api("/logout", {method: "POST"}); } catch { /* session may already be gone */ }
    state.session = null; render();
  }}, "Chiqish");
  // on a phone the menu is one swipeable row: keep the open section visible in it
  setTimeout(() => document.querySelector(".side nav [aria-current=page]")?.scrollIntoView({block: "nearest", inline: "center"}), 0);
  return h("div", {class: "layout"},
    h("aside", {class: "side"}, h("div", {class: "brand"}, "nte", h("b", {}, "uzb")), h("nav", {"aria-label": "Bo‘limlar"}, nav),
      h("div", {class: "who"}, h("span", {}, `${state.session.actor} · ${state.session.role_label}`), logout)),
    h("main", {id: "main"}, content));
}

// ---------- views ----------
async function dashboardView(root) {
  const data = await api("/dashboard");
  const u = data.users;
  const stats = [["Jami foydalanuvchi", u.total], ["Bugun yangi", u.new_today], ["7 kunda yangi", u.new_7d],
    ["Faol (24 soat)", u.active_24h], ["Faol (7 kun)", u.active_7d], ["Faol (30 kun)", u.active_30d],
    ["Bot foydalanuvchisi", u.bot], ["Mini App foydalanuvchisi", u.miniapp], ["Cheklangan", u.blocked],
    ["Botni bloklagan", u.bot_blocked], ["Yangi fikrlar", data.feedback_new]];
  const n = data.notifications_7d;
  put(root, 
    h("h1", {}, "Boshqaruv paneli"),
    h("div", {class: "grid"}, stats.map(([label, value]) => h("div", {class: "card stat"}, h("b", {}, value), h("span", {}, label)))),
    h("div", {class: "grid section"},
      h("div", {class: "card"}, h("h2", {}, "Bildirishnomalar (7 kun)"),
        h("p", {}, pill(`yuborildi ${n.sent}`, "ok"), " ", pill(`navbatda ${n.pending}`, "warn"), " ",
          pill(`xato ${n.failed}`, "bad"), " ", pill(`o‘tkazildi ${n.skipped}`))),
      h("div", {class: "card"}, h("h2", {}, "API holati"),
        h("p", {}, "Ma’lumotlar bazasi: ", pill(data.api.database, data.api.database === "ok" ? "ok" : "bad")),
        h("p", {}, "Bot tokeni: ", pill(data.api.bot_token_configured ? "sozlangan" : "yo‘q", data.api.bot_token_configured ? "ok" : "warn")),
        h("p", {}, "Kontent yozish: ", pill(data.api.content_writes_enabled ? "yoqilgan" : "o‘chiq", data.api.content_writes_enabled ? "ok" : "warn")),
        data.api.content.stale.length ? h("p", {}, pill("Eski nusxa: " + data.api.content.stale.join(", "), "warn")) : null)),
    h("div", {class: "card section"}, h("h2", {}, "So‘nggi admin amallari"),
      table([["Vaqt", r => fmtDate(r.created_at)], ["Kim", r => r.actor], ["Amal", r => r.action],
        ["Obyekt", r => [r.target_type, r.target_id].filter(Boolean).join(" #")]], data.recent_activity)));
}

function barChart(series, keyA, keyB) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "chart");
  svg.setAttribute("viewBox", "0 0 600 180");
  svg.setAttribute("role", "img");
  const max = Math.max(1, ...series.flatMap(row => [row[keyA], row[keyB]]));
  const width = 600 / series.length;
  series.forEach((row, index) => {
    [[keyA, ""], [keyB, "alt"]].forEach(([key, cls], offset) => {
      const height = (row[key] / max) * 150;
      const rect = document.createElementNS(ns, "rect");
      rect.setAttribute("x", String(index * width + offset * width * 0.45 + width * 0.05));
      rect.setAttribute("y", String(160 - height));
      rect.setAttribute("width", String(width * 0.4));
      rect.setAttribute("height", String(height));
      if (cls) rect.setAttribute("class", cls);
      const title = document.createElementNS(ns, "title");
      title.textContent = `${row.date}: ${row[key]}`;
      rect.append(title);
      svg.append(rect);
    });
    if (series.length <= 31 && index % Math.ceil(series.length / 8) === 0) {
      const label = document.createElementNS(ns, "text");
      label.setAttribute("x", String(index * width));
      label.setAttribute("y", "176");
      label.textContent = row.date.slice(5);
      svg.append(label);
    }
  });
  return svg;
}

async function analyticsView(root, days = "30") {
  const data = await api("/analytics?days=" + days);
  const tabs = h("div", {class: "tabs"}, ["7", "30", "90"].map(value =>
    h("button", {"aria-pressed": String(value === days), onclick: () => analyticsView(root, value)}, value + " kun")));
  const download = h("button", {onclick: async (event) => busy(event.currentTarget, async () => {
    const response = await api(`/analytics?days=${days}&format=csv`, {raw: true});
    const link = h("a", {href: URL.createObjectURL(await response.blob()), download: `nteuzb-analytics-${days}d.csv`});
    link.click();
  })}, "CSV yuklab olish");
  put(root, 
    h("h1", {}, "Analitika"), h("div", {class: "row"}, tabs, can("users.export") ? download : null),
    h("div", {class: "grid"}, [["DAU", data.dau], ["WAU", data.wau], ["MAU", data.mau]].map(([label, value]) =>
      h("div", {class: "card stat"}, h("b", {}, value), h("span", {}, label)))),
    h("div", {class: "card section"}, h("h2", {}, "Yangi va faol foydalanuvchilar"),
      h("div", {class: "legend"}, h("span", {}, h("span", {class: "dot"}), "yangi"), h("span", {}, h("span", {class: "dot alt"}), "faol")),
      barChart(data.series, "new_users", "active_users")),
    h("div", {class: "grid section"},
      h("div", {class: "card"}, h("h2", {}, "Eng ko‘p ochilgan bo‘limlar"),
        table([["Bo‘lim", r => r.section || "—"], ["Qayerda", r => r.surface], ["Soni", r => r.n]], data.top_sections)),
      h("div", {class: "card"}, h("h2", {}, "Mashhur kontent"),
        table([["Amal", r => r.kind], ["Tur", r => r.item_type || "—"], ["ID", r => r.item_id || "—"], ["Soni", r => r.n]], data.top_items))),
    h("p", {class: "muted section"}, "Faqat anonim, umumlashtirilgan ko‘rsatkichlar ko‘rsatiladi."));
}

async function usersView(root, page = 1, query = "", status = "") {
  const params = new URLSearchParams({page, ...(query ? {q: query} : {}), ...(status ? {status} : {})});
  const data = await api("/users?" + params);
  const search = h("input", {type: "search", placeholder: "Telegram ID, username yoki ism", value: query, maxlength: 64});
  const filter = h("select", {}, [["", "Barchasi"], ["active", "Faol"], ["blocked", "Cheklangan"], ["bot_blocked", "Botni bloklagan"]]
    .map(([value, label]) => h("option", {value, selected: value === status}, label)));
  const message = h("div");
  const actions = (user) => can("users.block") ? h("button", {class: user.is_blocked ? "" : "danger", onclick: async (event) => {
    const button = event.currentTarget;
    const block = !user.is_blocked;
    if (!(await confirmAction(block ? "Foydalanuvchini cheklash" : "Cheklovni olib tashlash",
      `${user.first_name || ""} (@${user.username || user.telegram_id}) uchun amalni tasdiqlaysizmi?`))) return;
    await busy(button, async () => {
      try {
        await api(`/users/${user.id}/${block ? "block" : "unblock"}`, {method: "POST", body: block ? {reason: "admin"} : undefined});
        await usersView(root, page, query, status);
      } catch (error) { notice(message, "error", error.message); }
    });
  }}, user.is_blocked ? "Cheklovni olish" : "Cheklash") : null;
  const exportButton = can("users.export") ? h("button", {onclick: async (event) => busy(event.currentTarget, async () => {
    const response = await api("/users.csv?" + new URLSearchParams({...(query ? {q: query} : {}), ...(status ? {status} : {})}), {raw: true});
    h("a", {href: URL.createObjectURL(await response.blob()), download: "nteuzb-users.csv"}).click();
  })}, "CSV eksport") : null;
  put(root, h("h1", {}, "Foydalanuvchilar"), message,
    h("form", {class: "row", onsubmit: (event) => { event.preventDefault(); usersView(root, 1, search.value.trim(), filter.value); }},
      search, filter, h("button", {class: "primary"}, "Qidirish"), exportButton),
    h("div", {class: "card section"}, table([
      ["ID", u => u.id], ["Telegram", u => u.telegram_id], ["Ism", u => [u.first_name, u.last_name].filter(Boolean).join(" ") || "—"],
      ["Username", u => u.username ? "@" + u.username : "—"], ["Ro‘yxatdan o‘tgan", u => fmtDate(u.created_at)],
      ["Oxirgi faollik", u => fmtDate(u.last_seen_at)],
      ["Holat", u => u.is_blocked ? pill("cheklangan", "bad") : u.bot_blocked ? pill("botni bloklagan", "warn") : pill("faol", "ok")],
      ["", u => h("div", {class: "row"}, h("button", {onclick: () => userDetail(root, u.id)}, "Ko‘rish"), actions(u))],
    ], data.items), pager(data, (next) => usersView(root, next, query, status))));
}

async function userDetail(root, id) {
  const user = await api("/users/" + id);
  const prefs = Object.entries(user.preferences).filter(([key]) => key !== "updated_at")
    .map(([key, value]) => pill(`${key}: ${value ? "yoqilgan" : "o‘chiq"}`, value ? "ok" : ""));
  put(root, 
    h("button", {onclick: () => usersView(root)}, "← Ro‘yxatga qaytish"),
    h("h1", {class: "section"}, [user.first_name, user.last_name].filter(Boolean).join(" ") || "Foydalanuvchi #" + user.id),
    h("div", {class: "card stack"},
      h("p", {}, `Telegram ID: ${user.telegram_id} · Username: ${user.username ? "@" + user.username : "—"} · Til: ${user.language_code || "—"}`),
      h("p", {}, `Ro‘yxatdan o‘tgan: ${fmtDate(user.created_at)} · Oxirgi faollik: ${fmtDate(user.last_seen_at)}`),
      h("p", {}, `Bot: ${fmtDate(user.last_bot_at)} · Mini App: ${fmtDate(user.last_miniapp_at)}`),
      user.is_blocked ? h("p", {}, pill("Cheklangan: " + (user.blocked_reason || "sabab ko‘rsatilmagan"), "bad")) : null,
      h("div", {class: "row"}, prefs)),
    h("div", {class: "grid section"},
      h("div", {class: "card"}, h("h2", {}, "Sevimlilar"), table([["Tur", r => r.item_type], ["Nomi", r => r.title]], user.favorites)),
      h("div", {class: "card"}, h("h2", {}, "So‘nggi faollik"),
        table([["Qayerda", r => r.surface], ["Amal", r => r.kind], ["Obyekt", r => [r.item_type, r.item_id].filter(Boolean).join(":")],
          ["Vaqt", r => fmtDate(r.created_at)]], user.recent_events))),
    h("div", {class: "card section"}, h("h2", {}, "Bildirishnomalar"),
      table([["Turi", r => r.kind], ["Sarlavha", r => r.title], ["Holat", r => r.status], ["Vaqt", r => fmtDate(r.created_at)]], user.notifications)));
}

const CONTENT_FIELDS = {
  promos: [["title", "Kod", "input"], ["url", "Manba havolasi (https)", "url"], ["expiry", "Oxirgi sana (Toshkent vaqti)", "date"]],
  news: [["title", "Sarlavha", "input"], ["url", "Havola (https)", "url"], ["description", "Qisqa izoh", "input"]],
  videos: [["title", "Nomi", "input"], ["url", "YouTube havolasi (https)", "url"], ["description", "Qisqa izoh", "input"]],
  missions: [["title", "O‘yindagi missiya nomi", "input"], ["url", "Video havolasi (https)", "url"], ["description", "Qisqa izoh", "input"]],
  links: [["title", "Nomi", "input"], ["url", "Havola (https)", "url"], ["description", "Qisqa izoh", "input"]],
  banners: [["title", "Nomi", "input"], ["url", "Manba havolasi (https)", "url"], ["description", "Qisqa izoh", "input"],
    ["start", "Boshlanishi (Toshkent vaqti)", "datetime-local"], ["end", "Tugashi (Toshkent vaqti)", "datetime-local"]],
  profiles: [["catalogKey", "Personaj yoki Arc", "profile"], ["role", "Jangdagi roli", "input"],
    ["story", "O‘zbekcha hikoya", "textarea"], ["build", "Yig‘ma va kuchaytirish tavsiyasi", "textarea"]],
};

async function contentView(root, kind = "promos", flash = "") {
  const meta = await api("/content");
  const message = h("div");
  if (flash) notice(message, "success", flash);
  const tabs = h("div", {class: "tabs"}, meta.kinds.map(item =>
    h("button", {"aria-pressed": String(item.id === kind), onclick: () => contentView(root, item.id)}, item.label)));
  put(root, h("h1", {}, "Kontent boshqaruvi"),
    h("p", {class: "muted"}, "O‘zgarishlar to‘g‘ridan-to‘g‘ri saytning bazasiga (Cloudflare) yoziladi va sayt, bot hamda Mini App’da darhol ko‘rinadi."),
    meta.writes_enabled ? null : h("div", {class: "notice error"}, "CONTENT_API_SECRET sozlanmagan — kontentni yozib bo‘lmaydi."),
    tabs, message);
  if (!meta.writes_enabled) return;
  let items;
  try { items = (await api("/content/" + kind)).items; } catch (error) { notice(message, "error", error.message); return; }

  const editor = (item) => {
    const inputs = {};
    const fields = CONTENT_FIELDS[kind].map(([name, label, type]) => {
      let input;
      if (type === "textarea") input = h("textarea", {name, maxlength: 1000}, item?.[name] || "");
      else if (type === "profile") input = h("select", {name, required: true}, h("option", {value: ""}, "Tanlang"),
        meta.profile_options.map(option => h("option", {value: option.key, selected: option.key === item?.[name]}, option.title)));
      else input = h("input", {name, type: type === "input" ? "text" : type, value: item?.[name] || "",
        required: ["title", "url", "start", "end"].includes(name), maxlength: name === "title" ? 120 : 2048});
      inputs[name] = input;
      return h("label", {}, label, input);
    });
    const save = h("button", {class: "primary", type: "submit"}, item ? "Saqlash" : "Qo‘shish");
    const remove = item ? h("button", {type: "button", class: "danger", onclick: async (event) => {
    const button = event.currentTarget;
      if (!(await confirmAction("O‘chirish", `«${item.title}» saytdan, botdan va Mini App’dan o‘chiriladi. Rostdan o‘chirasizmi?`, "Ha, o‘chirish"))) return;
      await busy(button, async () => {
        try { await api(`/content/${kind}/${item.id}?confirm=1`, {method: "DELETE"}); await contentView(root, kind, "O‘chirildi."); }
        catch (error) { notice(message, "error", error.message); }
      });
    }}, "O‘chirish") : null;
    return h("form", {class: "stack", onsubmit: async (event) => {
      event.preventDefault();
      const values = Object.fromEntries(Object.entries(inputs).map(([name, input]) => [name, input.value.trim()]).filter(([, v]) => v !== ""));
      await busy(save, async () => {
        try {
          await api(item ? `/content/${kind}/${item.id}` : `/content/${kind}`, {method: item ? "PUT" : "POST", body: {fields: values}});
          await contentView(root, kind, "Saqlandi. Sayt, bot va Mini App yangilandi.");
        } catch (error) { notice(message, "error", error.message); }
      });
    }}, h("div", {class: "form-grid"}, fields), h("div", {class: "row"}, save, remove));
  };

  root.append(
    h("div", {class: "card section"}, h("h2", {}, "Yangi yozuv"), editor(null)),
    h("div", {class: "card section stack"}, h("h2", {}, `Mavjud yozuvlar (${items.length})`),
      items.length ? items.map(item => h("details", {}, h("summary", {}, `${item.title} · ${fmtDate(item.created)}`), editor(item)))
        : h("p", {class: "muted"}, "Hozircha yozuv yo‘q.")));
  if (kind === "news") {
    try {
      const discovery = (await api("/content/discovery")).items;
      root.append(h("div", {class: "card section"}, h("h2", {}, "Google News’dan topilgan xabarlar"),
        h("p", {class: "muted"}, "Manbani tekshirib, o‘zbekcha sarlavha bilan «Yangilik» sifatida qo‘shing."),
        table([["Sarlavha", r => h("a", {href: r.url, target: "_blank", rel: "noopener noreferrer"}, r.title)],
          ["Manba", r => r.source], ["Sana", r => r.date]], discovery.slice(0, 20))));
    } catch { /* optional panel */ }
  }
}

async function broadcastsView(root) {
  const data = await api("/broadcasts");
  const message = h("div");
  const title = h("input", {required: true, maxlength: 120});
  const body = h("textarea", {maxlength: 3000});
  const url = h("input", {type: "url", placeholder: "https://…", maxlength: 2048});
  const image = h("input", {type: "url", placeholder: "https://… (ixtiyoriy rasm)", maxlength: 2048});
  const audience = h("select", {}, [["all", "Barcha bot foydalanuvchilari"], ["news", "Yangiliklarga obuna bo‘lganlar"],
    ["promocodes", "Promokodlarga obuna bo‘lganlar"], ["updates", "O‘yin yangilanishlariga obuna bo‘lganlar"],
    ["announcements", "E’lonlarga obuna bo‘lganlar"]].map(([value, label]) => h("option", {value}, label)));
  const create = h("button", {class: "primary", type: "submit"}, "Qoralama yaratish");
  const statusPill = (status) => pill(status, {done: "ok", sending: "warn", scheduled: "warn", cancelled: "bad"}[status] || "");

  const open = async (row) => {
    const preview = await api(`/broadcasts/${row.id}/preview`);
    const when = h("input", {type: "datetime-local"});
    const area = h("div", {class: "card section stack"},
      h("h2", {}, `#${row.id} · ${row.title}`), statusPill(row.status),
      h("p", {}, `Qabul qiluvchilar: ${preview.recipients} ta`),
      h("p", {class: "muted"}, "Telegram ko‘rinishi (HTML):"), h("div", {class: "preview"}, preview.telegram_html),
      preview.button ? h("p", {class: "muted"}, "Tugma: «Batafsil» → " + preview.button.inline_keyboard[0][0].url) : null,
      h("p", {}, `Yuborildi ${preview.stats.sent} · navbatda ${preview.stats.pending} · xato ${preview.stats.failed} · o‘tkazildi ${preview.stats.skipped}`));
    if (row.status === "draft") {
      area.append(h("label", {}, "Rejalashtirish (bo‘sh qoldirsangiz darhol yuboriladi, Toshkent vaqti)", when),
        h("button", {class: "primary", onclick: async (event) => {
    const button = event.currentTarget;
          if (!(await confirmAction("Yuborishni tasdiqlash", `Xabar ${preview.recipients} ta foydalanuvchiga yuboriladi. Davom etasizmi?`, "Ha, yuborish"))) return;
          await busy(button, async () => {
            try {
              await api(`/broadcasts/${row.id}/confirm`, {method: "POST",
                body: {confirm: true, ...(when.value ? {scheduled_at: when.value + ":00+05:00"} : {})}});
              await broadcastsView(root);
            } catch (error) { notice(message, "error", error.message); }
          });
        }}, "Tasdiqlash va yuborish"));
    }
    if (["draft", "scheduled", "sending"].includes(row.status)) {
      area.append(h("button", {class: "danger", onclick: async (event) => {
    const button = event.currentTarget;
        if (!(await confirmAction("Bekor qilish", "Yuborilmagan xabarlar bekor qilinadi.", "Ha, bekor qilish"))) return;
        await busy(button, async () => {
          try { await api(`/broadcasts/${row.id}/cancel`, {method: "POST"}); await broadcastsView(root); }
          catch (error) { notice(message, "error", error.message); }
        });
      }}, "Bekor qilish"));
    }
    put(root.querySelector("#broadcast-detail"), area);
  };

  put(root, h("h1", {}, "Xabar tarqatish"), message,
    h("p", {class: "muted"}, "Xabarlar sekundiga 20 tadan oshmagan tezlikda yuboriladi (Telegram chegarasi ~30/s). Bir xabar bir foydalanuvchiga faqat bir marta boradi."),
    h("form", {class: "card stack", onsubmit: async (event) => {
      event.preventDefault();
      await busy(create, async () => {
        try {
          const row = await api("/broadcasts", {method: "POST", body: {title: title.value.trim(), body: body.value.trim(),
            audience: audience.value, ...(url.value ? {url: url.value.trim()} : {}), ...(image.value ? {image_url: image.value.trim()} : {})}});
          await broadcastsView(root); await open(row);
        } catch (error) { notice(message, "error", error.message); }
      });
    }}, h("div", {class: "form-grid"}, h("label", {}, "Sarlavha", title), h("label", {}, "Auditoriya", audience),
      h("label", {}, "Havola", url), h("label", {}, "Rasm", image)), h("label", {}, "Matn", body), h("div", {}, create)),
    h("div", {id: "broadcast-detail"}),
    h("div", {class: "card section"}, h("h2", {}, "Tarix"), table([
      ["#", r => r.id], ["Sarlavha", r => r.title], ["Auditoriya", r => r.audience], ["Holat", r => statusPill(r.status)],
      ["Natija", r => `${r.stats.sent}/${r.recipients || r.stats.sent + r.stats.pending + r.stats.failed + r.stats.skipped}`],
      ["Vaqt", r => fmtDate(r.scheduled_at || r.created_at)], ["", r => h("button", {onclick: () => open(r)}, "Ochish")],
    ], data.items)));
}

async function feedbackView(root, status = "new", page = 1) {
  const data = await api("/feedback?" + new URLSearchParams({page, ...(status ? {status} : {})}));
  const message = h("div");
  const tabs = h("div", {class: "tabs"}, [["new", "Yangi"], ["reviewed", "Ko‘rilgan"], ["flagged", "Belgilangan"], ["resolved", "Hal qilingan"], ["", "Barchasi"]]
    .map(([value, label]) => h("button", {"aria-pressed": String(value === status), onclick: () => feedbackView(root, value)}, label)));
  const item = (row) => {
    const reply = h("textarea", {maxlength: 2000, placeholder: "Foydalanuvchiga javob (bot orqali yuboriladi)"});
    const note = h("textarea", {maxlength: 2000, placeholder: "Ichki izoh"}, row.admin_note || "");
    const select = h("select", {}, ["new", "reviewed", "flagged", "resolved"].map(value => h("option", {value, selected: value === row.status}, value)));
    const save = h("button", {class: "primary"}, "Saqlash");
    return h("details", {class: "card"}, h("summary", {}, `#${row.id} · ${row.category} · ${row.first_name || row.username || "anonim"} · ${fmtDate(row.created_at)}`),
      h("form", {class: "stack", onsubmit: async (event) => {
        event.preventDefault();
        await busy(save, async () => {
          try {
            const body = {status: select.value, admin_note: note.value.trim() || null};
            if (reply.value.trim()) body.reply = reply.value.trim();
            await api("/feedback/" + row.id, {method: "PATCH", body});
            await feedbackView(root, status, page);
          } catch (error) { notice(message, "error", error.message); }
        });
      }}, h("p", {}, row.message), row.reply ? h("p", {class: "muted"}, "Javob: " + row.reply) : null,
        h("label", {}, "Holat", select), h("label", {}, "Javob", reply), h("label", {}, "Izoh", note), h("div", {}, save)));
  };
  put(root, h("h1", {}, "Fikr-mulohazalar"), tabs, message,
    h("div", {class: "stack"}, data.items.length ? data.items.map(item) : h("p", {class: "muted"}, "Xabar yo‘q.")),
    pager(data, (next) => feedbackView(root, status, next)));
}

// The website's sync jobs run in GitHub Actions (the site lives on Cloudflare); "Run workflow" there starts one now.
const SITE_SYNC_URL = "https://github.com/kassiyaderoman-create/nteuzb/actions/workflows/sync.yml";

async function syncView(root) {
  const data = await api("/sync-jobs");
  const message = h("div");
  const siteJobs = new Map((data.site_status?.jobs || []).map(job => [job.job, job]));
  put(root, h("h1", {}, "Sinxronizatsiya markazi"), message,
    data.site_error ? h("div", {class: "notice error"}, data.site_error) : null,
    h("div", {class: "card"}, table([
      ["Vazifa", job => job.label], ["Qayerda", job => job.where === "website" ? "Sayt · har 30 daqiqa" : "Backend"],
      ["Oxirgi ishga tushish", job => fmtDate(siteJobs.get(job.id)?.startedAt)],
      ["Oxirgi muvaffaqiyat", job => fmtDate(siteJobs.get(job.id)?.lastSuccessAt)],
      ["Holat", job => { const s = siteJobs.get(job.id); return s ? pill(s.ok ? "ok" : "xato", s.ok ? "ok" : "bad") : "—"; }],
      ["", job => job.where === "website" ? h("a", {href: SITE_SYNC_URL, target: "_blank", rel: "noopener"}, "GitHub’da ↗")
        : can("sync.run") ? h("button", {onclick: async (event) => busy(event.currentTarget, async () => {
        try {
          const result = await api(`/sync-jobs/${job.id}/run`, {method: "POST"});
          notice(message, result.ok ? "success" : "error", `${job.label}: ${result.ok ? "bajarildi" : "xato"}`);
          setTimeout(() => syncView(root), 800);
        } catch (error) { notice(message, "error", error.message); }
      })}, "Hozir ishga tushirish") : null],
    ], data.jobs)),
    data.site_status ? h("div", {class: "card section"}, h("h2", {}, "Saytdagi lentalar (yozuvlar soni)"),
      table([["Lenta", r => r[0]], ["Yozuvlar", r => r[1]]], Object.entries(data.site_status.feeds))) : null,
    h("div", {class: "card section"}, h("h2", {}, "Backend ishga tushirishlari"),
      table([["Vazifa", r => r.job], ["Kim", r => r.trigger], ["Natija", r => pill(r.ok ? "ok" : "xato", r.ok ? "ok" : "bad")],
        ["Tafsilot", r => r.detail], ["Vaqt", r => fmtDate(r.started_at)]], data.recent_runs)));
}

async function auditView(root, page = 1) {
  const data = await api("/audit-logs?page=" + page);
  put(root, h("h1", {}, "Audit jurnali"), h("div", {class: "card"}, table([
    ["Vaqt", r => fmtDate(r.created_at)], ["Kim", r => `${r.actor} (${r.role})`], ["Amal", r => r.action],
    ["Obyekt", r => [r.target_type, r.target_id].filter(Boolean).join(" #")], ["Tafsilot", r => r.details || ""], ["IP", r => r.ip || ""],
  ], data.items), pager(data, (next) => auditView(root, next))));
}

async function adminsView(root) {
  const data = await api("/admin-users");
  const message = h("div");
  const username = h("input", {required: true, pattern: "[a-z0-9_.\\-]{3,32}", placeholder: "kichik harflar, 3–32"});
  const password = h("input", {type: "password", required: true, minlength: 12, autocomplete: "new-password"});
  const role = h("select", {}, h("option", {value: "moderator"}, "Moderator"), h("option", {value: "admin"}, "Admin"));
  const create = h("button", {class: "primary"}, "Hisob yaratish");
  put(root, h("h1", {}, "Admin hisoblari"), message,
    h("p", {class: "muted"}, "Umumiy sayt paroli bilan kirgan foydalanuvchi SuperAdmin hisoblanadi. Bu yerda cheklangan hisoblar yaratiladi."),
    h("form", {class: "card stack", onsubmit: async (event) => {
      event.preventDefault();
      await busy(create, async () => {
        try { await api("/admin-users", {method: "POST", body: {username: username.value.trim(), password: password.value, role: role.value}}); await adminsView(root); }
        catch (error) { notice(message, "error", error.message); }
      });
    }}, h("div", {class: "form-grid"}, h("label", {}, "Login", username), h("label", {}, "Parol (kamida 12 belgi)", password),
      h("label", {}, "Rol", role)), h("div", {}, create)),
    h("div", {class: "card section"}, table([
      ["Login", r => r.username], ["Rol", r => r.role], ["Holat", r => pill(r.is_active ? "faol" : "o‘chirilgan", r.is_active ? "ok" : "bad")],
      ["Oxirgi kirish", r => fmtDate(r.last_login_at)],
      ["", r => h("button", {class: r.is_active ? "danger" : "", onclick: async (event) => {
    const button = event.currentTarget;
        if (!(await confirmAction(r.is_active ? "Hisobni o‘chirish" : "Hisobni yoqish", `${r.username} hisobi uchun amalni tasdiqlaysizmi?`))) return;
        await busy(button, async () => {
          try { await api("/admin-users/" + r.id, {method: "PATCH", body: {is_active: !r.is_active}}); await adminsView(root); }
          catch (error) { notice(message, "error", error.message); }
        });
      }}, r.is_active ? "O‘chirish" : "Yoqish")],
    ], data.items)));
}

const RENDERERS = {dashboard: dashboardView, analytics: analyticsView, users: usersView, content: contentView,
  broadcasts: broadcastsView, feedback: feedbackView, sync: syncView, audit: auditView, admins: adminsView};

async function render() {
  if (!state.session) { put(app, loginView()); return; }
  const root = h("div", {}, h("p", {class: "muted"}, "Yuklanmoqda…"));
  put(app, layout(root));
  try { await RENDERERS[state.view](root); }
  catch (error) { if (state.session) notice(root, "error", error.message); }
}

// Opened from the bot's web_app button: Telegram's signed initData signs a linked admin in automatically.
const telegram = window.Telegram && window.Telegram.WebApp;
state.telegramNotice = "";

(async () => {
  try { state.session = await api("/session"); } catch { state.session = null; }
  if (!state.session && telegram && telegram.initData) {
    telegram.ready();
    telegram.expand();
    try {
      state.session = await api("/telegram-webapp", {method: "POST", body: {init_data: telegram.initData}});
    } catch (error) {
      state.telegramNotice = error.message;
    }
  }
  render();
})();
