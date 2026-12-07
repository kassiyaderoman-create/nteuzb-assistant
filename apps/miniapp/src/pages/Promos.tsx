import { useState } from "react";
import { api } from "../api";
import { useQuery } from "../query";
import { daysLeft, formatDay } from "../format";
import { copyText, haptic } from "../telegram";
import { Empty, ErrorState, External, PageHeader, Skeleton, useToast } from "../components/ui";
import type { Promo } from "../types";

function PromoCard({item}: { item: Promo }) {
  const toast = useToast();
  const [copied, setCopied] = useState(false);
  const left = daysLeft(item.expiry);
  const copy = async () => {
    const ok = await copyText(item.code);
    haptic(ok ? "success" : "error");
    setCopied(ok);
    toast(ok ? `${item.code} nusxalandi` : "Nusxalab bo‘lmadi — kodni qo‘lda belgilang", ok ? "ok" : "error");
    if (ok) { api.event("copy_code", "promocode", item.code); setTimeout(() => setCopied(false), 1800); }
  };
  const expired = item.status === "expired";
  return (
    <div className={"promo" + (expired ? " expired" : "")}>
      <div className="promo-top">
        <code className="promo-code">{item.code}</code>
        <span className={"pill " + (expired ? "bad" : item.status === "active" ? "ok" : "warn")}>
          {expired ? "Muddati o‘tgan" : item.status === "active" ? "Faol" : "Tasdiqlanmagan"}</span>
      </div>
      <dl className="promo-facts">
        <div><dt>Amal qiladi</dt><dd>{item.expiry ? `${formatDay(item.expiry)} gacha` : "Muddati ko‘rsatilmagan"}
          {!expired && left !== null && left <= 3 ? <span className="pill warn">{left <= 0 ? "bugun oxirgi kun" : `${left} kun qoldi`}</span> : null}</dd></div>
        <div><dt>Mukofot</dt><dd className="muted">Manbada ko‘rsatilmagan</dd></div>
        <div><dt>Manba</dt><dd>{item.origin_label}</dd></div>
      </dl>
      <div className="actions">
        {!expired ? <button type="button" className={"btn primary" + (copied ? " done" : "")} onClick={copy}>{copied ? "✓ Nusxalandi" : "Kodni nusxalash"}</button> : null}
        <External url={item.source_url}>Manba ↗</External>
      </div>
    </div>
  );
}

export function Promos() {
  const promos = useQuery("promos", () => api.promocodes());
  const [tab, setTab] = useState<"active" | "expired">("active");
  const items = promos.data?.items.filter(item => (tab === "active" ? item.status !== "expired" : item.status === "expired")) ?? [];
  return (
    <div className="stack">
      <PageHeader title="Promokodlar" subtitle="Faqat nteuzb jamoasi tekshirgan kodlar" />
      <div className="segmented" role="tablist" aria-label="Promokod holati">
        <button type="button" role="tab" aria-selected={tab === "active"} onClick={() => setTab("active")}>
          Faol {promos.data ? `(${promos.data.counts.active + promos.data.counts.unverified})` : ""}</button>
        <button type="button" role="tab" aria-selected={tab === "expired"} onClick={() => setTab("expired")}>
          Muddati o‘tgan {promos.data ? `(${promos.data.counts.expired})` : ""}</button>
      </div>
      <p className="muted small">O‘yinda: Sozlamalar → Promokod. Mukofot yoki muddat manbada bo‘lmasa, biz uni taxmin qilmaymiz.</p>
      {promos.loading ? <Skeleton rows={3} variant="card" /> : promos.error ? <ErrorState error={promos.error} retry={promos.refetch} />
        : items.length ? items.map(item => <PromoCard key={item.id} item={item} />)
          : <Empty title={tab === "active" ? "Hozircha faol kod yo‘q" : "Muddati o‘tgan kodlar yo‘q"}
            text={tab === "active" ? "Yangi kod chiqqanda bildirishnoma olish uchun Profil → Bildirishnomalar bo‘limini yoqing." : undefined} />}
    </div>
  );
}
