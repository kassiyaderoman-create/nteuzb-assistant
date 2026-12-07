import { test } from "node:test";
import assert from "node:assert/strict";
import { isTelegramLaunchHash, parse } from "../src/router";
import { daysLeft, formatDateTime, formatDay, safeHttps } from "../src/format";

test("router parses routes, ids and queries", () => {
  assert.equal(parse("").name, "home");
  assert.equal(parse("#/").name, "home");
  assert.deepEqual(parse("#/characters/zero-female").params, {id: "zero-female"});
  const route = parse("#/news?q=elyms&category=update");
  assert.equal(route.name, "news");
  assert.equal(route.query.get("q"), "elyms");
  assert.equal(parse("#/guides/mission-the%20x").params.id, "mission-the x");
  assert.equal(parse("#/nope/x/y").name, "notFound");
  assert.equal(parse("#/news/%E0%A4%A").name, "notFound", "malformed escapes do not crash");
});

test("dates are shown in Uzbek and Tashkent time", () => {
  assert.equal(formatDay("2026-11-09"), "9-noyabr, 2026");
  assert.equal(formatDay(null), "—");
  assert.equal(formatDateTime("2026-12-07T05:12:00Z"), "07.12.2026 10:12");
  assert.equal(daysLeft("2026-12-10", new Date("2026-12-07T10:00:00+05:00")), 3);
  assert.equal(daysLeft(null), null);
});

test("only https (or local dev) URLs are used for images", () => {
  assert.equal(safeHttps("https://a.example/x.webp"), "https://a.example/x.webp");
  assert.equal(safeHttps("http://127.0.0.1:8888/a.webp"), "http://127.0.0.1:8888/a.webp");
  assert.equal(safeHttps("javascript:alert(1)"), null);
  assert.equal(safeHttps("http://evil.example/a.webp"), null);
});

test("Telegram launch parameters in the hash open the home page", () => {
  assert.equal(parse("#tgWebAppData=query_id%3DAA&tgWebAppVersion=8.0&tgWebAppPlatform=android").name, "home");
  assert.equal(parse("#tgWebAppVersion=8.0").name, "home");
  assert.equal(isTelegramLaunchHash("#/characters"), false);
  assert.equal(parse("#/nope").name, "notFound");
});

test("search route parses its query", () => {
  const route = parse("#/search?q=adler");
  assert.equal(route.name, "search");
  assert.equal(route.query.get("q"), "adler");
});
