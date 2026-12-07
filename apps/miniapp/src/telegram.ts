// Thin, typed wrapper over Telegram's Web App SDK (telegram-web-app.js).
// Everything degrades gracefully when the page is opened in a normal browser.

interface TgButton { show(): void; hide(): void; onClick(cb: () => void): void; offClick(cb: () => void): void }
interface TgWebApp {
  initData: string;
  colorScheme: "light" | "dark";
  themeParams: Record<string, string>;
  platform: string;
  version: string;
  ready(): void;
  expand(): void;
  isVersionAtLeast(version: string): boolean;
  setHeaderColor?(color: string): void;
  setBackgroundColor?(color: string): void;
  openLink(url: string, options?: { try_instant_view?: boolean }): void;
  openTelegramLink(url: string): void;
  BackButton: TgButton;
  HapticFeedback?: { impactOccurred(style: string): void; notificationOccurred(type: string): void; selectionChanged(): void };
  onEvent(event: string, cb: () => void): void;
  disableVerticalSwipes?(): void;
}

declare global {
  interface Window { Telegram?: { WebApp?: TgWebApp } }
}

export const webApp: TgWebApp | undefined = typeof window !== "undefined" ? window.Telegram?.WebApp : undefined;

export function initTelegram(): void {
  if (!webApp) return;
  try {
    webApp.ready();
    webApp.expand();
    if (webApp.isVersionAtLeast("6.1")) {
      webApp.setHeaderColor?.("#0a0e1a");
      webApp.setBackgroundColor?.("#0a0e1a");
    }
    if (webApp.isVersionAtLeast("7.7")) webApp.disableVerticalSwipes?.();
    applyScheme();
    webApp.onEvent("themeChanged", applyScheme);
  } catch {
    /* older clients: keep defaults */
  }
}

function applyScheme(): void {
  document.documentElement.dataset.scheme = webApp?.colorScheme === "light" ? "light" : "dark";
}

export const initData = (): string => webApp?.initData ?? "";
export const insideTelegram = (): boolean => Boolean(webApp?.initData);

export function haptic(kind: "light" | "success" | "error" | "select" = "light"): void {
  const feedback = webApp?.HapticFeedback;
  if (!feedback || !webApp?.isVersionAtLeast("6.1")) return;
  if (kind === "select") feedback.selectionChanged();
  else if (kind === "light") feedback.impactOccurred("light");
  else feedback.notificationOccurred(kind);
}

export function openExternal(url: string): void {
  if (!/^https:\/\//.test(url)) return;
  if (webApp) {
    if (/^https:\/\/t\.me\//.test(url)) webApp.openTelegramLink(url);
    else webApp.openLink(url);
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

let backHandler: (() => void) | null = null;
export function setBackButton(visible: boolean, onBack: () => void): void {
  const button = webApp?.BackButton;
  if (!button || !webApp?.isVersionAtLeast("6.1")) return;
  if (backHandler) button.offClick(backHandler);
  backHandler = visible ? onBack : null;
  if (visible) { button.onClick(onBack); button.show(); } else button.hide();
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.className = "sr-only";
    document.body.append(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  }
}
