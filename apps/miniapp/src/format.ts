const TZ = "Asia/Tashkent";
const parts = new Intl.DateTimeFormat("en-GB", {timeZone: TZ, day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23"});
const MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"];

/** "2026-11-09" -> "9-noyabr, 2026" (Uzbek, written out so no locale data is needed). */
export function formatDay(value: string | null | undefined): string {
  if (!value) return "—";
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (!match) return value;
  return `${Number(match[3])}-${MONTHS[Number(match[2]) - 1]}, ${match[1]}`;
}

/** ISO timestamp -> "07.12.2026 10:12" in Tashkent time. */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const p = Object.fromEntries(parts.formatToParts(date).map(part => [part.type, part.value]));
  return `${p.day}.${p.month}.${p.year} ${p.hour}:${p.minute}`;
}

export function daysLeft(expiry: string | null, today = new Date()): number | null {
  if (!expiry) return null;
  const local = new Intl.DateTimeFormat("sv-SE", {timeZone: TZ}).format(today);
  return Math.round((Date.parse(expiry) - Date.parse(local)) / 86_400_000);
}

export const plural = (n: number, word: string): string => `${n} ta ${word}`;

export const safeHttps = (url: string | null | undefined): string | null =>
  url && /^https:\/\//.test(url) ? url : url && /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?\//.test(url) ? url : null;
