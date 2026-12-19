"use client";

import { Copy, useCopy, useLanguage } from "@/components/language/LanguageProvider";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { LoadingMark } from "@/components/Doodles";
import { HowToFind } from "@/components/help/HowToFind";
import { HandlesEditor } from "@/components/instagram/HandlesEditor";
import { LearnedList } from "@/components/instagram/LearnedList";
import { OwnTopPosts } from "@/components/instagram/OwnTopPosts";
import { SectionHeader } from "@/components/SectionHeader";
import { StepLink } from "@/components/trial/StepLink";
import { endpoints, type InstagramBriefPayload } from "@/lib/api";
import { IconArrowLeft } from "@/lib/icons";
import { toast } from "@/lib/ui";

/**
 * What the post writer learned from Instagram, in the owner's words.
 *
 * Posts used to come out generic because the writer saw nothing from Instagram. Now it
 * learns from the business's own best posts and from accounts the owner names, and this
 * page is where the owner (a) names those accounts, (b) reads what was learned, each
 * lesson pointing at the real post it came from, and (c) is asked to connect Instagram
 * when it is not — the one dark button in that state. Connected, the page asks for
 * nothing unless there is no brief yet, and then its one ask is to build it.
 */
export default function InstagramPage() {
  const t = useCopy();
  const { locale } = useLanguage();
  const [data, setData] = useState<InstagramBriefPayload | null>(null);
  const [loadError, setLoadError] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNote, setRefreshNote] = useState("");
  const [failures, setFailures] = useState<Record<string, string>>({});

  useEffect(() => {
    endpoints
      .instagramBrief()
      .then(setData)
      .catch((err) => setLoadError(err instanceof Error ? err.message : "לא הצלחנו לטעון את הנתונים."));
  }, []);

  async function refresh() {
    setRefreshing(true);
    setRefreshNote("");
    try {
      const result = await endpoints.refreshInstagramBrief();
      const { refresh: outcome, ...payload } = result;
      setData(payload);
      setFailures(
        Object.fromEntries(outcome.competitors.filter((item) => !item.ok).map((item) => [item.handle, item.error_he]))
      );
      if (outcome.status === "empty") setRefreshNote(outcome.reason_he);
      else toast(t("למדנו מחדש מהאינסטגרם"));
    } catch (err) {
      setRefreshNote(err instanceof Error ? err.message : t("לא הצלחנו ללמוד מהאינסטגרם. נסו שוב בעוד כמה דקות."));
    } finally {
      setRefreshing(false);
    }
  }

  const header = <SectionHeader section="business" title={t("מה מצליח באינסטגרם")} />;

  if (!data) {
    return (
      <AppShell>
        <div className="mx-auto max-w-3xl">
          {header}
          {loadError ? (
            <p role="alert" className="text-[15px] text-[color:var(--danger)]">
              {loadError}
            </p>
          ) : (
            <LoadingMark label={t("טוענים את מה שלמדנו…")} />
          )}
        </div>
      </AppShell>
    );
  }

  const connected = data.meta_connected;
  const brief = data.brief;
  // The page's one dark button: connect when not connected; build the first brief when
  // connected and there is none. Once a brief exists, relearning is a quiet control.
  const refreshIsPrimary = connected && !brief;
  // Accounts the stored brief could not read (not found, not a business account…), so a
  // typo shows on its chip without a fresh refresh. A refresh's own answer overrides it.
  const briefFailures: Record<string, string> = Object.fromEntries(
    (brief?.sources.competitors ?? [])
      .filter((entry) => !entry.ok && entry.error_he)
      .map((entry) => [entry.handle, entry.error_he])
  );

  // The filled state is the product's one blue button (DESIGN-STANDARD §4), not a dark one.
  const refreshButton = connected ? (
    <button
      type="button"
      onClick={() => void refresh()}
      disabled={refreshing}
      aria-busy={refreshing}
      className={
        refreshIsPrimary
          ? "drawn-button mt-4 inline-flex min-h-12 w-full items-center justify-center bg-[var(--primary)] px-6 text-[15px] text-white hover:bg-[var(--primary-dark)] sm:w-auto"
          : "inline-flex min-h-11 shrink-0 items-center rounded-[12px] border border-[var(--rule-dark)] bg-[var(--paper)] px-4 text-[14px] font-semibold text-[color:var(--ink)] shadow-[0_1px_2px_color-mix(in_srgb,var(--ink)_5%,transparent)] transition-colors hover:bg-[var(--soft)] disabled:text-[color:var(--ink-muted)]"
      }
    >
      {refreshing ? t("לומדים…") : refreshIsPrimary ? t("ללמוד מהאינסטגרם") : t("לרענן")}
    </button>
  ) : null;

  return (
    <AppShell>
      <div className="mx-auto max-w-3xl">
        {/* The page title already says what this is: relearning sits beside it, so the
            findings start right under the title (text budget, DESIGN-STANDARD §6). */}
        <SectionHeader section="business" title={t("מה מצליח באינסטגרם")} action={brief ? refreshButton : undefined} />

        <div className="space-y-10 sm:space-y-12">
          {connected ? null : (
            <section className="paper px-5 py-6 sm:px-7 sm:py-7">
              <p className="text-lg font-bold tracking-tight text-[color:var(--ink)]"><Copy text="האינסטגרם עוד לא מחובר" /></p>
              {data.meta_ready ? (
                <>
                  <p className="mt-1.5 max-w-[40em] text-[15px] leading-7 text-[color:var(--ink-soft)]">
                    <Copy text="אחרי החיבור נלמד ממה שכבר הצליח לכם ומהחשבונות שתבחרו." /></p>
                  <Link
                    href="/integrations"
                    className="drawn-button group mt-5 inline-flex min-h-12 w-full items-center justify-center gap-2 bg-[var(--primary)] px-6 text-[15px] text-white hover:bg-[var(--primary-dark)] sm:w-auto"
                  >
                    <Copy text="לחבר את האינסטגרם" /><IconArrowLeft className="h-4 w-4 transition-transform duration-200 group-hover:-translate-x-0.5" />
                  </Link>
                  <div className="mt-2 flex flex-wrap items-center gap-x-5">
                    <HowToFind topic="instagram_business" label={t("לראות מה צריך כדי לחבר")} />
                    <StepLink stepKey="instagram" />
                  </div>
                </>
              ) : (
                <p className="mt-1.5 text-[15px] leading-7 text-[color:var(--ink-soft)]">{data.empty_reason}</p>
              )}
            </section>
          )}

          {connected || brief ? (
            <section aria-label={t("מה למדנו")}>
              {brief ? null : (
                <h2 className="text-lg font-bold tracking-tight text-[color:var(--ink)]">
                  <Copy text="מה למדנו" /></h2>
              )}
              {brief ? (
                <LearnedList brief={brief} />
              ) : (
                <>
                  <p className="mt-1.5 text-[15px] leading-7 text-[color:var(--ink-soft)]">{data.empty_reason}</p>
                  {refreshButton}
                </>
              )}
              {refreshNote ? (
                <p role="status" className="mt-3 rounded-[12px] bg-[var(--sand)] px-4 py-3 text-[14px] leading-6 text-[color:var(--sand-dark)]">
                  {refreshNote}
                </p>
              ) : null}
            </section>
          ) : null}

          <OwnTopPosts posts={data.own_top_posts} />

          {data.weekly?.length ? (
            <section aria-labelledby="weekly-heading">
              <h2 id="weekly-heading" className="text-lg font-bold tracking-tight"><Copy text="השראה מהשבוע" /></h2>
              <p className="mt-1 text-[15px] leading-6 text-[var(--ink-soft)]"><Copy text="כשמכינים תוכן חדש, אפשר לשאוב מכאן רעיונות שמתאימים למותג שלכם." /></p>
              <ul className="mt-3 divide-y divide-[var(--rule)]">
                {data.weekly.map((item) => (
                  <li key={item.platform === "instagram" ? item.source : item.reader[locale]} className="py-3">
                    {item.platform === "instagram" ? (
                      <>
                        <a className="inline-flex min-h-11 items-center gap-2 underline underline-offset-4" href={item.source} target="_blank" rel="noopener noreferrer">
                          <bdi dir="ltr">@{item.handle}</bdi>
                          <time dir="ltr">{item.posted}</time>
                        </a>
                        {item.opening && <p dir="auto" className="break-words text-[15px]">{item.opening}</p>}
                      </>
                    ) : (
                      <>
                        <a className="inline-flex min-h-11 flex-wrap items-center gap-2 underline underline-offset-4" href={item.source} target="_blank" rel="noopener noreferrer">
                          <Copy text="דירוג הסרטונים בטיקטוק" />
                          <bdi dir="ltr">{item.market} · {item.observed}</bdi>
                        </a>
                        {item.promotion === "sponsored" && <span className="ms-2 text-sm text-[var(--ink-soft)]"><Copy text="תוכן ממומן" /></span>}
                        <p dir="auto" className="text-[15px] leading-6">{item.reader[locale]}</p>
                      </>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          <HandlesEditor
            handles={data.handles}
            max={data.max_handles}
            failures={{ ...briefFailures, ...failures }}
            onSaved={(handles) => setData((prev) => (prev ? {
              ...prev, handles,
              weekly: prev.weekly?.filter((item) => item.platform !== "instagram" || handles.includes(item.handle)),
            } : prev))}
          />
        </div>
      </div>
    </AppShell>
  );
}
