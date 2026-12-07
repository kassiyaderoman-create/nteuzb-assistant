import { test } from "node:test";
import assert from "node:assert/strict";

// A fake Telegram environment must exist before the API module reads initData.
(globalThis as unknown as { window: unknown }).window = {Telegram: {WebApp: {initData: "query_id=1&user=%7B%7D&auth_date=1&hash=x"}}};
const { api, ApiError, configureApi, login } = await import("../src/api");

type Call = { url: string; init: RequestInit };
function fakeFetch(handler: (call: Call, index: number) => { status: number; body: unknown }) {
  const calls: Call[] = [];
  const impl = (async (url: string, init: RequestInit = {}) => {
    const call = {url, init};
    calls.push(call);
    const {status, body} = handler(call, calls.length - 1);
    return new Response(JSON.stringify(body), {status, headers: {"content-type": "application/json"}});
  }) as unknown as typeof fetch;
  return {calls, impl};
}
const user = {id: 1, telegram_id: 42, first_name: "A"};
const later = () => Math.floor(Date.now() / 1000) + 3600;

test("login sends initData once and attaches the bearer token", async () => {
  const {calls, impl} = fakeFetch(call => call.url.endsWith("/auth/telegram")
    ? {status: 200, body: {access_token: "tok1", expires_at: later(), user}} : {status: 200, body: {items: []}});
  configureApi({fetch: impl, baseUrl: "https://api.test", reset: true});
  await Promise.all([login(), login()]);
  assert.equal(calls.filter(c => c.url.endsWith("/auth/telegram")).length, 1, "concurrent logins are de-duplicated");
  assert.deepEqual(JSON.parse(String(calls[0].init.body)), {init_data: "query_id=1&user=%7B%7D&auth_date=1&hash=x"});
  await api.favorites();
  const headers = calls.at(-1)!.init.headers as Record<string, string>;
  assert.equal(headers.authorization, "Bearer tok1");
  assert.equal(calls.at(-1)!.init.credentials, "omit", "no cookies are sent to the API");
});

test("an expired token triggers exactly one re-login and retry", async () => {
  let logins = 0;
  const {calls, impl} = fakeFetch(call => {
    if (call.url.endsWith("/auth/telegram")) { logins++; return {status: 200, body: {access_token: "tok" + logins, expires_at: later(), user}}; }
    const auth = (call.init.headers as Record<string, string>).authorization;
    return auth === "Bearer tok1" ? {status: 401, body: {error: {code: "invalid_token", message: "expired"}}} : {status: 200, body: {items: [1]}};
  });
  configureApi({fetch: impl, reset: true});
  const result = await api.favorites();
  assert.deepEqual(result, {items: [1]});
  assert.equal(logins, 2);
  assert.equal(calls.length, 4);
});

test("API errors keep the server's Uzbek message; network failures are friendly", async () => {
  configureApi({fetch: fakeFetch(() => ({status: 404, body: {error: {code: "not_found", message: "Personaj topilmadi."}}})).impl, reset: true});
  await assert.rejects(api.character("x"), (error: unknown) => error instanceof ApiError && error.message === "Personaj topilmadi." && error.status === 404);
  configureApi({fetch: (async () => { throw new TypeError("offline"); }) as unknown as typeof fetch});
  await assert.rejects(api.news({}), (error: unknown) => error instanceof ApiError && error.status === 0 && /Internet/.test(error.message));
});

test("query strings skip empty values and ids are encoded", async () => {
  const {calls, impl} = fakeFetch(() => ({status: 200, body: {}}));
  configureApi({fetch: impl, reset: true});
  await api.news({q: "", category: "update", page: 2});
  await api.guide("mission-a/b");
  assert.equal(calls[0].url, "https://api.test/api/v1/news?category=update&page=2");
  assert.equal(calls[1].url, "https://api.test/api/v1/guides/mission-a%2Fb");
});
