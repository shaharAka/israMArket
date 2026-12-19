"use client";

import { useState } from "react";
import { useCopy } from "@/components/language/LanguageProvider";
import { formatDate, formatMonth, type AccountDetail, type CostItem } from "@/lib/admin";

function usd(value: number) {
  return <bdi className="tabular-nums" dir="ltr">{value > 0 && value < 0.0001 ? "<$0.0001" : "$" + value.toFixed(value > 0 && value < 1 ? 4 : 2)}</bdi>;
}

function total(items: CostItem[]) {
  return items.reduce((sum, item) => sum + item.cost_usd, 0);
}

function PostCosts({ items }: {items: CostItem[]}) {
  const t = useCopy();
  const first = items[0];
  const operations: Record<string, string> = {
    text: t("ניסוח"), rewrite: t("ניסוח"), polish: t("ליטוש"), design: t("עיצוב"),
    plan: t("תכנון"), research: t("מחקר"), image: t("תמונה"), video: t("סרטון"),
    video_edit: t("עריכת סרטון"), legacy: t("נתונים קודמים"), assistant: t("ניתוח וכתיבה"),
  };
  return (
    <details className="border-t border-[var(--rule)] py-1">
      <summary className="cursor-pointer py-2">
        <span className="min-w-0 flex-1">{first.number ? t("פוסט {arg_0}", {arg_0: first.number}) :
          first.post_uid ? <bdi dir="ltr" className="break-all">{first.post_uid}</bdi> : t("ללא שיוך לפוסט")}</span>
        <span className="font-semibold">{usd(total(items))}</span>
      </summary>
      {items.map((row, index) => (
        <div key={index} className="flex flex-wrap items-baseline justify-between gap-x-2 py-1.5 text-xs text-[var(--ink-soft)]">
          <span className="min-w-0 break-words">
            <bdi>{formatMonth(row.month)}</bdi> · {operations[row.operation] ?? row.operation} · <bdi dir="ltr">{row.model} × {row.calls}</bdi>
            {row.state === "failed" && <> · {t("נכשל")}</>}
            {row.basis === "tokens" && <span className="block">
              {t("לפי דיווח הספק")} · {t("טוקנים בקלט")} {row.input_tokens.toLocaleString()} · {t("בפלט")} {row.output_tokens.toLocaleString()}
            </span>}
            {row.seconds > 0 && <> · {row.seconds} {t("שניות")}</>}
          </span>
          <span>{row.held_usd ? <>{t("בהמתנה")} {usd(row.held_usd)}</> :
            row.ceiling_usd ? <>{t("תקרה בלבד")} {usd(row.ceiling_usd)}</> : usd(row.cost_usd)}</span>
        </div>
      ))}
    </details>
  );
}

export function Consumption({detail}: {detail: AccountDetail}) {
  const t = useCopy();
  const [period, setPeriod] = useState(detail.costs[0]?.month ?? "");
  const labels = {image: t("תמונות"), video: t("סרטונים"), assistant: t("כתיבה, ניתוח ותמלול")};
  const {budget, costs} = detail;
  const selected = costs.filter(item => !period || item.month === period);
  const sum = (field: "total_usd" | "models_usd" | "images_usd" | "videos_usd" | "audio_usd" | "held_usd" | "ceiling_usd") =>
    selected.reduce((value, item) => value + item[field], 0);
  return (
    <div className="scroll-mt-24 space-y-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
        {budget.tier === "trial" ? t("מכסת ניסיון") : t("מכסת מנוי")}
        <span className="text-xs font-normal"><bdi>{formatDate(budget.start)}</bdi> – <bdi>{formatDate(budget.end)}</bdi></span>
      </div>
      {budget.buckets.map(bucket => (
        bucket.included === 0 ? (
          <div className="text-[var(--ink-soft)]" key={bucket.kind}>{labels[bucket.kind]} · {t("לא כלול")}</div>
        ) : <div key={bucket.kind}>
          <div className="flex flex-wrap justify-between gap-1">
            <span>{labels[bucket.kind]} · <bdi dir="ltr">{bucket.used} / {bucket.included}</bdi></span>
            <span>{t("יתרה")} <bdi dir="ltr">{usd(bucket.available_usd)} / {usd(bucket.cap_usd)}</bdi></span>
          </div>
          {bucket.cap_usd > 0 && <div className="my-1 h-1.5 overflow-hidden rounded-full bg-[var(--rule)]">
            <div className="h-full rounded-full bg-[var(--primary)]" style={{width: Math.min(100, 100*(1-bucket.available_usd/bucket.cap_usd)) + "%"}} />
          </div>}
          <div className="text-xs text-[var(--ink-muted)]">
            {t("ניסיונות")} <bdi dir="ltr">{bucket.attempts} / {bucket.max_attempts}</bdi>
            {bucket.reserved > 0 && <> · {t("בהמתנה")} {bucket.reserved} ({usd(bucket.held_usd)})</>}
          </div>
        </div>
      ))}
      <div className="border-t border-[var(--rule)] pt-4">
        <label className="flex flex-wrap items-center justify-between gap-2">
          {t("עלות משוערת לפי חודש שימוש")}
          <select className="min-h-11 rounded-lg border border-[var(--rule)] bg-[var(--paper)] px-2" value={period} onChange={e=>setPeriod(e.target.value)}>
            <option value="">{t("ארבעת החודשים האחרונים")}</option>
            {costs.map(row=><option key={row.month} value={row.month}>{formatMonth(row.month)}</option>)}
          </select>
        </label>
        <div className="my-2 text-2xl font-bold">{usd(sum("total_usd"))}</div>
        <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[var(--ink-soft)]">
          <span>{t("טקסט")} {usd(sum("models_usd"))}</span>
          <span>{labels.image} {usd(sum("images_usd"))}</span>
          <span>{labels.video} {usd(sum("videos_usd"))}</span>
          <span>{t("תמלול")} {usd(sum("audio_usd"))}</span>
        </div>
        {(sum("held_usd") + sum("ceiling_usd") > 0) && <p className="mt-2">
          {t("מחוץ לסכום")}
          {sum("held_usd") > 0 && <> · {t("בהמתנה")} {usd(sum("held_usd"))}</>}
          {sum("ceiling_usd") > 0 && <> · {t("תקרה בלבד")} {usd(sum("ceiling_usd"))}</>}
        </p>}
        <p className="mt-2 text-xs text-[var(--ink-muted)]">{t("העלות מחושבת לפי השימוש ותעריפי הספקים. המכסה משותפת לכל העסקים בחשבון.")}</p>
      </div>
      {detail.campaign_costs.map(group => {
        const items = group.items.filter(item=>!period || item.month===period);
        if (!items.length) return null;
        const posts = new Map<string, CostItem[]>();
        for (const row of items) {
          if (!posts.has(row.post_uid)) posts.set(row.post_uid, []);
          posts.get(row.post_uid)!.push(row);
        }
        const workspace = detail.businesses.find(b=>b.id===group.workspace_id);
        return (
          <details key={group.workspace_id+"-"+group.campaign} className="rounded-xl border border-[var(--rule)] px-3">
            <summary className="cursor-pointer py-3 font-semibold">
              <span className="min-w-0 flex-1 break-words">
                <bdi>{workspace?.name || t("חשבון")}</bdi> · {group.campaign ? <>{t("קמפיין")} <bdi>{formatMonth(group.campaign)}</bdi></> : t("ללא שיוך לקמפיין")}
              </span>
              {usd(total(items))}
            </summary>
            {Array.from(posts, ([uid, rows])=><PostCosts key={uid} items={rows} />)}
          </details>
        );
      })}
    </div>
  );
}
