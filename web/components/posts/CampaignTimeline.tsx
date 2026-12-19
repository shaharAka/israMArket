"use client";

import Link from "next/link";
import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import { CardStage, cardSize } from "@/components/CardCanvas";
import { ArtworkResult } from "@/components/feedback/ResultReveal";
import { CampaignOverview } from "./CampaignOverview";
import { CampaignBrief } from "./CampaignBrief";
import { CampaignDirection } from "./CampaignDirection";
import { lifecycleOf, ownerNeedsOf } from "@/lib/postLifecycle";
import { postDay, postWeek } from "./postMeta";
import { CampaignWeek } from "./CampaignWeek";
import { CampaignPostCard } from "./CampaignPostCard";
import { useCopy, useLanguage } from "@/components/language/LanguageProvider";
import { billingEndpoints, type MediaAllowance } from "@/lib/billing";
import { campaignEndpoints, protectedPost, supportsLayout, type CampaignRevision, type RevisionKind, type Music, type TitleStyle, type VideoOptions } from "@/lib/campaign";
import { ApiError, endpoints, type RoadmapPost, type StrategyPayload, type Asset } from "@/lib/api";
import { downloadCardPng, renderCardPng } from "@/lib/cardExport";
import { LOCALE_META } from "@/lib/i18n/locales";
import { CampaignVideoOverlay, CampaignVideoPreview } from "./CampaignVideo";
import styles from "./campaign.module.css";

const REVISION_LABEL: Record<RevisionKind, string> = { polish: "עריכה של צילום שלכם", text: "הנוסח", layout: "קומפוזיציה אחרת", image: "התמונה", video: "סרטון חדש", video_edit: "שינוי בסרטון", finish: "סרטון שיש לכם" };

// תכלית: לראות איך הפוסטים מתחברים לתוכנית, ולבחור מה ליצור או לשפר.
// מסר: לכל פוסט תפקיד בסדרה. הפעולה הבאה: לבחור טיוטה ולבחון גרסה חדשה.
// המכסה מוצגת לפני יצירה. שינוי לא נכנס לתוכנית עד שבעל העסק שומר אותו.
export function CampaignTimeline() {
  const t = useCopy();
  const { locale } = useLanguage();
  const [strategy, setStrategy] = useState<StrategyPayload | null>(null);
  // The workspace response carries this account's approved identity. Avoid an
  // independent brand request or a cached identity left by another sign-in.
  const dna = strategy?.brand_dna || null;
  const [allowance, setAllowance] = useState<MediaAllowance | null>(null);
  const [history, setHistory] = useState<CampaignRevision[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [active, setActive] = useState("");
  const [viewWeek, setViewWeek] = useState<number | null>(null);
  const [instruction, setInstruction] = useState("");
  const [kind, setKind] = useState<RevisionKind>("polish");
  const upload = useRef<HTMLInputElement>(null);
  const [uploadError, setUploadError] = useState("");
  const [inspirationId, setInspirationId] = useState<number>();
  const [transcribe, setTranscribe] = useState(false);
  const [corrections, setCorrections] = useState<string[]>();
  const [captionOnly, setCaptionOnly] = useState(false);
  const [originalId, setOriginalId] = useState<number>();
  const [clipStart, setClipStart] = useState(0);
  const [clipEnd, setClipEnd] = useState<number>();
  const [uploading, setUploading] = useState(false);
  const [revision, setRevision] = useState<CampaignRevision | null>(null);
  const [showOriginal, setShowOriginal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [assetId, setAssetId] = useState<number | undefined>();
  const [overlayHeadline, setOverlayHeadline] = useState("");
  const [seconds, setSeconds] = useState(8);
  const [titleMode, setTitleMode] = useState<"timed" | "manual" | "none" | undefined>();
  const [titleStyle, setTitleStyle] = useState<TitleStyle>();
  const [music, setMusic] = useState<Music>();
  const [titles, setTitles] = useState<string[]>();
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState<number | undefined>();
  const overlay = useRef<HTMLDivElement>(null);
  const [panelVisible, setPanelVisible] = useState(false);
  const canvas = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLElement>(null);
  // Retain an id after an uncertain HTTP outcome: retrying joins the same request.
  const submission = useRef<{ key: string; id: string; options: VideoOptions } | null>(null);

  async function reload() {
    const [plan, limits, versions] = await Promise.all([
      endpoints.postsWorkspace(), billingEndpoints.mediaAllowance(), campaignEndpoints.history(),
    ]);
    setStrategy(plan); setAllowance(limits); setHistory(versions.revisions);
    const pending = versions.revisions.find(r => r.state === "working" || r.state === "ready" || r.state === "failed");
    if (pending) { setRevision(pending); setActive(pending.items[0]?.uid || ""); const post=plan.roadmap.posts.find(post=>post.uid===pending.items[0]?.uid); if(post)setViewWeek(postWeek(post)); }
    setReady(true);
  }
  useEffect(() => { let live = true;
    Promise.all([endpoints.postsWorkspace(), billingEndpoints.mediaAllowance(), campaignEndpoints.history()])
      .then(([plan, limits, versions]) => {
        if (!live) return;
        setStrategy(plan); setAllowance(limits); setHistory(versions.revisions); setReady(true);
        const pending = versions.revisions.find(r => ["working", "ready", "failed"].includes(r.state));
        if (pending) { setRevision(pending); setActive(pending.items[0]?.uid || ""); const post=plan.roadmap.posts.find(post=>post.uid===pending.items[0]?.uid); if(post)setViewWeek(postWeek(post)); }
        const query=new URLSearchParams(window.location.search);
        const week=Number(query.get("week"));
        if(!pending && query.has("week") && Number.isInteger(week) && plan.roadmap.posts.some(post=>postWeek(post)===week))setViewWeek(week);
        const focused=plan.roadmap.posts.find(post=>post.uid===query.get("focus"));
        if(focused && !pending){setActive(focused.uid!);setStart(focused.video_finish?.start ?? 0);setEnd(focused.video_finish?.end ?? undefined);setOverlayHeadline(focused.overlay_headline || focused.overlay_text || "");if(!protectedPost(focused))setSelected([focused.uid!]);}
      }).catch(error => { if (live) { setReady(true); if(!(error instanceof ApiError && error.status===404))setError("לא הצלחנו לפתוח את הפוסטים. נסו לטעון שוב."); } });
    return () => { live = false; };
  }, []);
  useEffect(() => {
    if (revision?.state !== "working") return;
    let live = true;
    const timer = window.setInterval(() => {
      campaignEndpoints.get(revision.id).then(next => {
        if (!live) return;
        setRevision(next);
        if (next.state !== "working") {
          campaignEndpoints.history().then(res => { if (live) setHistory(res.revisions); }).catch(() => {});
          billingEndpoints.mediaAllowance().then(res => { if (live) setAllowance(res); }).catch(() => {});
        }
      }).catch(() => { if (live) setError("לא הצלחנו לבדוק את הגרסה. הפוסטים השמורים לא השתנו; נסו לטעון שוב."); });
    }, 2500);
    return () => { live = false; window.clearInterval(timer); };
  }, [revision?.id, revision?.state]);
  useEffect(() => {
    if (!panel.current) return;
    const observer = new IntersectionObserver(([entry]) => setPanelVisible(entry.isIntersecting), { threshold: 0.1 });
    observer.observe(panel.current);
    return () => observer.disconnect();
  }, [active, ready]);

  useEffect(() => {
    endpoints.assets().then(r => setAssets(list => list.length ? [...list,
      ...r.assets.filter(a => !a.url.endsWith(".svg") && !list.some(saved => saved.id === a.id))
    ] : r.assets.filter(a => !a.url.endsWith(".svg")))).catch(() => {});
  }, []);
  const posts = strategy?.roadmap?.posts || [];
  const currentIndex = posts.findIndex(p => p.uid === active);
  const current = posts[currentIndex];
  const item = revision?.items.find(i => i.uid === active);
  const proposed = item?.proposal;
  const displayed = proposed && !showOriginal && ["ready", "failed"].includes(revision?.state || "") ? proposed : current;
  const weeks = [...new Set(posts.map(postWeek))].sort((a,b) => a - b);
  const nextPost = [...posts].sort((a,b)=>(postDay(a)||"9999").localeCompare(postDay(b)||"9999")).find(post=>["needs_owner","ready"].includes(lifecycleOf(post)))
    || posts.find(post=>lifecycleOf(post)==="approved");
  const visibleWeek = viewWeek ?? (current ? postWeek(current) : nextPost ? postWeek(nextPost) : weeks[0]);
  const changing = uploading || busy || revision?.state === "working";
  const reviewing = revision?.state === "ready" || revision?.state === "failed";
  const videoKind = kind === "video" || kind === "video_edit" || kind === "finish";
  const layoutAvailable = Boolean(current && supportsLayout(current) && posts.filter(p => selected.includes(p.uid || "")).every(supportsLayout));
  // Keep the edited overlay mounted during PNG capture. Setting busy must not
  // replace it with the original headline while export waits for its fonts.
  const saved = !assetId && kind !== "video" ? current?.video_finish : undefined;
  const mode = titleMode ?? (kind === "video" || saved?.titles.length ? "timed" : "manual");
  const soundtrack = music ?? saved?.music ?? (kind === "video" ? "auto" : "none");
  const treatment = titleStyle ?? saved?.title_style ?? (kind === "video" ? "auto" : "clean");
  const lines = titles ?? (saved?.titles.length ? saved.titles : ["", "", ""]);
  const segments = mode === "timed" && kind === "finish" && saved && start === saved.start && end === saved.end
    ? current?.creative_direction?.edit?.subtitles ?? [] : [];
  const editingOverlay = mode === "manual" && kind === "finish" && !reviewing && selected.includes(active);
  const overlayPost = editingOverlay && displayed ? { ...displayed, overlay_headline: overlayHeadline, overlay_text: overlayHeadline, has_overlay: Boolean(overlayHeadline.trim()) } : displayed;
  const footage = kind === "finish" && !reviewing && selected.includes(active) ? assets.find(a => a.id === (assetId || current?.video_raw_asset_id))?.url : undefined;
  const originals = assets.filter(a => ["upload","site","url"].includes(a.source));
  const original = originals.find(a => a.id === (originalId ?? current?.video_raw_asset_id ?? current?.image_asset_id));
  const references = originals.filter(a => a.kind === "image" && a.id !== original?.id);
  const inspiration = references.find(a => a.id === inspirationId);
  const polishing = kind === "polish" && !reviewing && selected.includes(active);
  const rawPreview = polishing && originalId ? original : undefined;
  const cleanPhoto = displayed?.creative_direction?.caption_only && !displayed.has_overlay && !displayed.video_url ? displayed.image_url : undefined;
  const mayCreate = kind === "polish" ? Boolean(polishing && original && selected.length === 1 && !changing)
    : (!videoKind || kind === "video" || mode !== "timed" || lines.every(line => line.trim())) && (kind !== "layout" || layoutAvailable) && (!videoKind || selected.length === 1) && ((kind !== "finish" && kind !== "video_edit") || Boolean(assetId || current?.video_raw_asset_id || current?.video_asset_id)) && selected.length > 0 && !changing && !reviewing && (
    (kind === "layout" && layoutAvailable) || kind === "finish" || (kind === "text" ? Boolean(instruction.trim()) : kind === "image" ?
      Boolean(allowance?.images.generation_available && selected.length <= allowance.images.remaining) :
      Boolean(allowance?.videos.generation_available && allowance.videos.remaining > 0 && (kind !== "video_edit" || instruction.trim()))));
  function showRevisionItem(uid: string) {
    setActive(uid);setShowOriginal(false);
    const post=posts.find(post=>post.uid===uid);if(post)setViewWeek(postWeek(post));
    requestAnimationFrame(()=>panel.current?.scrollIntoView({behavior:window.matchMedia("(prefers-reduced-motion: reduce)").matches?"auto":"smooth",block:"start"}));
  }
  function selectWeek(week: number) {
    setViewWeek(week);
    const url=new URL(window.location.href);url.searchParams.set("week",String(week));url.searchParams.delete("focus");
    window.history.replaceState(window.history.state,"",url.pathname+url.search);
  }
  function resetFinish() {
    setCorrections(undefined); setTranscribe(false); setInspirationId(undefined);
    setTitles(undefined); setTitleMode(undefined); setTitleStyle(undefined); setMusic(undefined);
  }
  function pickOriginal(id?: number) {
    setInspirationId(undefined); setTranscribe(false); setCaptionOnly(false); setOriginalId(id); setClipStart(0); setClipEnd(undefined); setUploadError("");
  }
  async function uploadOriginal(file?: File) {
    if (!file || changing) return;
    setUploading(true); setUploadError("");
    try {
      const {asset} = await endpoints.uploadAsset(file);
      setAssets(list => [asset, ...list.filter(item => item.id !== asset.id)]);
      pickOriginal(asset.id);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : t("לא הצלחנו להעלות את הקובץ. נסו שוב."));
    } finally { setUploading(false); }
  }
  function choose(post: RoadmapPost) {
    if (uploading) return;
    pickOriginal();
    if (active !== post.uid) setInstruction("");
    resetFinish();
    if (!post.uid) return;
    setActive(post.uid); setShowOriginal(false); setAssetId(undefined); setStart(post.video_finish?.start ?? 0); setEnd(post.video_finish?.end ?? undefined); setOverlayHeadline(post.overlay_headline || post.overlay_text || "");
    requestAnimationFrame(() => panel.current?.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" }));
    if (protectedPost(post)) return;
    if (reviewing || changing) return;
    if (active !== post.uid) setKind("polish");
    setSelected(old => old.includes(post.uid!) ? old.filter(uid => uid !== post.uid) : old.length < 3 ? [...old, post.uid!] : old);
  }
  async function create() {
    setBusy(true); setError("");
    try {
      const key = JSON.stringify({ selected, kind, instruction, original: original?.id, inspiration: inspiration?.id, transcribe, corrections, captionOnly, clipStart, clipEnd, assetId, start, end, overlayHeadline, mode, lines, treatment, seconds, soundtrack });
      if (submission.current?.key !== key) {
        const options: VideoOptions = kind === "polish" ? {
          asset_id: original?.id, inspiration_id: inspiration?.id, caption_only: captionOnly, ...(!captionOnly && original?.kind === "video" ? {start:clipStart, end:clipEnd, transcribe} : {}),
        } : videoKind ? {
          ...(kind === "video" ? { seconds, directed: mode === "timed" } : { asset_id: assetId, start, end }),
          music: soundtrack, title_style: treatment,
          ...(segments.length && corrections ? { subtitles: corrections } : {}),
          ...(mode === "timed" && kind !== "video" ? { titles: lines } : {}),
          ...(mode === "manual" && kind === "finish" ? { overlay_headline: overlayHeadline } : {}),
          ...(mode === "manual" && overlay.current ? { overlay_png: await renderCardPng(overlay.current, { width: 720, height: 1280 }) } : {}),
        } : {};
        submission.current = { key, id: crypto.randomUUID().replaceAll("-", ""), options };
      }
      const next = await campaignEndpoints.create(selected, kind, instruction, submission.current.id, submission.current.options);
      setRevision(next); setActive(selected[0]); setViewWeek(postWeek(posts.find(post=>post.uid===selected[0])!)); setShowOriginal(false);
      setHistory(old => [next, ...old.filter(r => r.id !== next.id)]);
      billingEndpoints.mediaAllowance().then(setAllowance).catch(() => {});
    } catch (e) { setError(e instanceof Error ? e.message : "לא הצלחנו להכין את הגרסה. נסו שוב."); }
    finally { setBusy(false); }
  }
  async function decide(row: CampaignRevision, action: "keep" | "undo" | "discard") {
    setBusy(true); setError("");
    try {
      const result = await campaignEndpoints.choose(row.id, action);
      if (result.strategy) setStrategy(previous=>({ ...result.strategy!, campaign_brief: previous?.campaign_brief }));
      endpoints.assets().then(r => setAssets(r.assets.filter(a => !a.url.endsWith(".svg")))).catch(() => {});
      setHistory(old => old.map(r => r.id === row.id ? result.revision : r));
      setRevision(null); setSelected([]); setActive(""); pickOriginal(); setInstruction(""); setKind("polish"); setShowOriginal(false); submission.current = null;
    } catch (e) { setError(e instanceof Error ? e.message : "לא הצלחנו לשמור. נסו שוב."); }
    finally { setBusy(false); }
  }
  async function download() {
    if (!displayed) return;
    const downloadUrl = displayed.video_url || cleanPhoto;
    if (downloadUrl) {
      setBusy(true); setError("");
      try {
        const response = await fetch(downloadUrl, { credentials: "include" });
        if (!response.ok) throw new Error();
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a"); link.href = url; link.download = downloadUrl.split("/").pop() || "campaign"; link.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch { setError("לא הצלחנו להוריד את הסרטון. נסו שוב."); }
      finally { setBusy(false); }
      return;
    }
    if (!canvas.current) { setError("לא הצלחנו להוריד את הפוסט. נסו שוב."); return; }
    setBusy(true); setError("");
    const { w, h } = cardSize(displayed.format);
    const result = await downloadCardPng(canvas.current, { width: w, height: h, title: displayed.title });
    if (!result.ok) setError(result.error);
    setBusy(false);
  }
  return <div className={styles.workspace}>
    <header className={styles.heading}>
      <div><Link href="/posts" className={styles.textAction}>{t("כל הפוסטים")}</Link>
        <h1>{t("הקמפיין שלכם")}</h1>
        <p>{strategy?.business_name}</p>
      </div>
      {allowance ? <div className={styles.balance} aria-label={t("המכסה שנותרה")}>
        <span>{t("{arg_0} תמונות", { arg_0: allowance.images.remaining })}</span>
        <span>{t("{arg_0} סרטונים", { arg_0: allowance.videos.remaining })}</span>
        {allowance.resets_at ? <span>{t("מתחדש ב־{arg_0}", { arg_0: new Date(allowance.resets_at).toLocaleDateString(LOCALE_META[locale].formatLocale, { day: "numeric", month: "short" }) })}</span> : null}
        <Link href="/assets">{t("התמונות והסרטונים שלכם")}</Link>
      </div> : null}
    </header>
    {error ? <div className={styles.error} role="alert">{t(error)} <button onClick={() => void reload().catch(() => setError("לא הצלחנו לפתוח את הפוסטים. נסו לטעון שוב."))}>{t("לטעון שוב")}</button></div> : null}
    {!ready ? <p aria-live="polite">{t("פותחים את הקמפיין…")}</p> : null}
    {ready && strategy ? <CampaignOverview strategy={strategy}/> : null}
    {ready && !posts.length && !error ? <div className={styles.empty}><p>{t(strategy?.post_workspace_only ? "הפוסטים שתכינו יופיעו כאן לפי השבוע שלהם." : "מכינים את הפוסטים לפי המטרות והתוכנית שלכם.")}</p><Link href={strategy?.post_workspace_only ? "/posts?create=1" : "/strategy"}>{t(strategy?.post_workspace_only ? "ליצור פוסט משלכם" : "להכין את פוסטי החודש")}</Link></div> : null}
    {posts.length ? <>
      {(reviewing || changing) && revision ? <section className={styles.nextTask} aria-label={t("הגרסה שבעבודה")}>
        <div><h2>{t(changing ? "מכינים את הגרסה החדשה…" : "הגרסה החדשה מחכה לבדיקה שלכם")}</h2><p dir="auto">{revision.items.map(item=>item.original.title).join(" · ")}</p></div>
        <button type="button" className={styles.textAction} onClick={()=>showRevisionItem(revision.items[0]?.uid || "")}>{t("לחזור לגרסה")}</button>
      </section> : <section className={styles.nextTask} aria-label={t("הצעד הבא בקמפיין")}>
        <div><h2>{t(nextPost ? lifecycleOf(nextPost)==="approved" ? "מוכן להכנה לפרסום" : "הפוסט הבא שמחכה לכם" : "מה לומדים מהקמפיין?")}</h2>
          <p dir="auto">{nextPost ? `${nextPost.title}${ownerNeedsOf(nextPost)[0]?.text ? ` · ${ownerNeedsOf(nextPost)[0].text}` : ""}` : t("נבדוק את התוצאות כדי לבחור מה לשפר בהמשך.")}</p></div>
        <Link className={styles.textAction} href={nextPost ? `/posts?post=${posts.indexOf(nextPost)}&from=campaign&week=${postWeek(nextPost)}` : "/performance"}>{t(nextPost ? lifecycleOf(nextPost)==="approved" ? "להכין לפרסום" : "לבדוק ולאשר" : "לראות תוצאות")}</Link>
      </section>}
      <nav className={styles.weekNav} aria-label={t("שבועות הקמפיין")}>
        {weeks.map(week=><button key={week} type="button" aria-pressed={visibleWeek===week} onClick={()=>selectWeek(week)}>
          <strong>{week ? t("שבוע {arg_0}",{arg_0:week}) : t("ללא שבוע")}</strong>
          <span>{posts.filter(post=>postWeek(post)===week).length===1 ? t("פוסט אחד") : t("{arg_0} פוסטים",{arg_0:posts.filter(post=>postWeek(post)===week).length})}</span>
        </button>)}
      </nav>
      <div className={styles.timeline}>
        {weeks.filter(week=>week===visibleWeek).map(week => <CampaignWeek key={week} week={week} posts={posts.filter(post => postWeek(post) === week)} strategy={strategy}>
          {posts.map((post, index) => ({ post, index })).filter(({ post }) => postWeek(post) === week)
            .sort((a, b) => (postDay(a.post) || "9999").localeCompare(postDay(b.post) || "9999"))
            .map(({ post, index }) => <CampaignPostCard key={post.uid || index} post={post} strategy={strategy!}
              selected={selected.includes(post.uid || "")}
              disabled={!protectedPost(post) && !selected.includes(post.uid || "") && selected.length >= 3 && !reviewing}
              onChoose={() => choose(post)} editorHref={`/posts?post=${index}&from=campaign&week=${week}`} />)}
        </CampaignWeek>)}
      </div>
      {selected.length > 0 && !panelVisible && !reviewing && !changing ? <div className={styles.selectionBar}>
        <span>{t("{arg_0} מתוך 3 פוסטים נבחרו", { arg_0: selected.length })}</span>
        <button className={styles.primary} onClick={() => { setActive(selected[0]); setViewWeek(postWeek(posts.find(post=>post.uid===selected[0])!)); requestAnimationFrame(()=>panel.current?.scrollIntoView({ behavior: "smooth", block: "start" })); }}>{t("לעבוד על הפוסטים שבחרתם")}</button>
      </div> : null}
      {displayed && current && postWeek(current)===visibleWeek ? <section ref={panel} className={styles.studio} aria-label={t("הגרסה החדשה")}>
        <header className={styles.studioHeading}><h2 dir="auto">{displayed.title}</h2><Link href={`/posts?post=${currentIndex}&from=campaign&week=${visibleWeek}`}>{t("לבדיקה ולאישור בעורך")}</Link></header>
        <div className={styles.previewColumn}>
          <div className={styles.preview}><ArtworkResult scope={`${active}:${showOriginal ? "original" : "result"}`} source={rawPreview?.url || footage || displayed.video_url || displayed.image_url || ""} pending={revision?.state === "working" && revision.items.some(item => item.uid === active) && ["polish", "image", "video", "video_edit", "finish"].includes(revision.kind)} label={t("מכינים את הגרסה החדשה…")}>{rawPreview ? rawPreview.kind === "video"
            ? <video src={rawPreview.url} controls playsInline preload="metadata" aria-label={t("הסרטון שלכם")} />
            : <Image unoptimized width={600} height={600} className={styles.originalPreview} src={rawPreview.url} alt={rawPreview.description || t("התמונה שלכם")} />
            : cleanPhoto ? <Image unoptimized width={600} height={600} className={styles.originalPreview} src={cleanPhoto} alt={displayed.title}/>
            : footage && editingOverlay && overlayPost ? <CampaignVideoPreview url={footage} post={overlayPost} dna={dna} brand={strategy?.brand_language || undefined} businessName={strategy?.business_name || ""} /> : footage || displayed.video_url ? <video src={footage || displayed.video_url} controls playsInline preload="metadata" aria-label={displayed.title} /> : <CardStage post={displayed} brand={strategy?.brand_language} dna={dna} businessName={strategy?.business_name || ""} canvasRef={canvas} photoSizes="400px" />}</ArtworkResult></div>
          <div className={styles.exportOverlay} aria-hidden="true"><CampaignVideoOverlay ref={overlay} post={overlayPost || displayed} dna={dna} brand={strategy?.brand_language || undefined} businessName={strategy?.business_name || ""} /></div>
          {proposed && reviewing ? <div className={styles.compare}><button aria-pressed={!showOriginal} onClick={() => setShowOriginal(false)}>{t("הגרסה החדשה")}</button><button aria-pressed={showOriginal} onClick={() => setShowOriginal(true)}>{t("הגרסה הקודמת")}</button></div> : null}
          {!rawPreview && displayed.creative_direction && <details className={styles.storyboard} open={reviewing && revision?.kind === "polish" && !showOriginal}>
            <summary>{t("הרעיון מאחורי הפוסט")}</summary>
            <p dir="auto">{displayed.creative_concept}</p>
            <p dir="auto">{displayed.creative_direction.platform_treatment}</p>
            {displayed.creative_direction.shots?.map(shot => <p key={shot.start} dir="auto"><bdi dir="ltr">{shot.start}–{t("{arg_0} שניות", {arg_0:shot.end})}</bdi> · {shot.action}</p>)}
          </details>}
          {!rawPreview && <p className={styles.caption} dir="auto">{displayed.caption}</p>}
          {!rawPreview && <button disabled={busy} onClick={() => void download()} className={styles.textAction}>{t("להוריד את הפוסט")}</button>}
        </div>
        <div className={styles.controls}>
          <CampaignBrief post={current} audience={current.audience_name || ""} dna={dna} />
          {changing ? <p role="status">{uploading ? t("מעלים את הקובץ…") : t("מכינים את הגרסה החדשה…")}</p> : reviewing && revision ? <div className={styles.decision}>
            <h2>{t("איך נראית הגרסה החדשה?")}</h2>
            <p>{t("עברו על הפוסטים שבחרתם לפני השמירה.")}</p>
            {revision.items.map(i => <button key={i.uid} aria-pressed={active === i.uid} onClick={() => showRevisionItem(i.uid)}>{i.original.title}{i.error ? ` · ${t(i.error)}` : ""}</button>)}
            {revision.state === "failed" ? <p role="alert">{t(revision.error || "לא כל הגרסאות הושלמו. הפוסטים הקודמים נשארו שמורים.")}</p> : null}
            {revision.items.some(i => i.state === "ready") ? <button disabled={busy} className={styles.primary} onClick={() => void decide(revision, "keep")}>{t(revision.state === "ready" ? "לשמור את הגרסה החדשה" : "לשמור רק את הגרסאות שהושלמו")}</button> : null}
            <button disabled={busy} className={styles.textAction} onClick={() => void decide(revision, "discard")}>{t("להשאיר את הגרסה הקודמת")}</button>
          </div> : protectedPost(current) ? <Link href={`/posts?post=${currentIndex}&from=campaign&week=${visibleWeek}`} className={styles.textAction}>{t("לצפות בפוסט שאושר")}</Link> : <form className={styles.form} onSubmit={e => { e.preventDefault(); if (mayCreate) void create(); }}>
            {kind === "text" && <CampaignDirection post={current} onUse={value=>{setSelected([active]);setInstruction(value);}} />}
            <h2>{t("מה תרצו לשנות?")}</h2>
            <div className={styles.choices}>
              {([ ["polish", t("הצילום שלי")], ["text", t("הנוסח")], ...(layoutAvailable ? [["layout", t("העיצוב")] as const] : []),
                  ["finish", t("עריכת וידאו")] ] as const).map(([value,label]) =>
                <button key={value} type="button" aria-pressed={kind===value} onClick={() => {resetFinish(); setKind(value);}}>{label}</button>)}
            </div>
            {kind === "polish" && <div className={`${styles.originals} ${styles.videoOptions}`}>
              <p>{t("נבנה את הפוסט סביב מה שצילמתם. נציע נוסח וכיתוב שמתאימים לקהל ולמטרה, ונשמור על הצילום המקורי.")}</p>
              {selected.length > 1 ? <button type="button" className={styles.textAction} onClick={()=>setSelected([active])}>{t("לערוך רק את הפוסט הזה")}</button> : <>
                <input ref={upload} hidden type="file" accept="image/jpeg,image/webp,image/png,image/gif,image/avif,video/mp4,video/quicktime,video/webm"
                  onChange={event => {const file=event.target.files?.[0];event.target.value="";void uploadOriginal(file);}}/>
                <button type="button" className={styles.addOriginal} disabled={uploading} onClick={()=>upload.current?.click()}>
                  {uploading ? t("מעלים את הקובץ…") : t("להעלות תמונה או סרטון")}</button>
                {uploadError && <p role="alert" className={styles.error}>{uploadError}</p>}
                {originals.length > 0 && <><span>{t("או לבחור מהספרייה")}</span>
                  <div className={styles.originalStrip}>
                    {originals.map((asset,i) => <button type="button" key={asset.id} aria-pressed={asset.id === original?.id}
                      aria-label={asset.description || t("קובץ {arg_0}",{arg_0:i+1})} onClick={()=>pickOriginal(asset.id)}>
                      {asset.kind==="video" ? <><video preload="metadata" muted playsInline src={asset.url+"#t=0.1"}/><span aria-hidden>▶</span></> : <Image unoptimized width={74} height={84} loading="lazy" src={asset.url} alt=""/>}
                    </button>)}
                  </div></>}
                {original && references.length > 0 && <details>
                  <summary>{t("תמונה להשראה (לא חובה)")}</summary>
                  <p>{t("ניקח מהדוגמה את הסגנון ונשמור על הצילום, הצבעים והשפה שלכם.")}</p>
                  <div className={styles.originalStrip}>
                    {references.map((ref,i) => <button type="button" key={ref.id} aria-pressed={ref.id === inspiration?.id}
                      aria-label={ref.description || t("קובץ {arg_0}",{arg_0:i+1})}
                      onClick={()=>setInspirationId(ref.id === inspiration?.id ? undefined : ref.id)}>
                      <Image unoptimized width={74} height={84} loading="lazy" src={ref.url} alt=""/>
                    </button>)}
                  </div>
                </details>}
                {original && <label className={styles.captionOnly}><input type="checkbox" checked={captionOnly} onChange={e=>setCaptionOnly(e.target.checked)}/>{t("רק לכתוב את הפוסט, בלי לשנות את הקובץ")}</label>}
                {!original && current.photo_hint_he && locale === "he" && <p dir="auto"><strong>{t("מה כדאי לצלם?")}</strong> {current.photo_hint_he}</p>}
                {!captionOnly && original?.kind === "video" && <><p>{t("בחרו קטע של עד 30 שניות. הקול המקורי יישאר בסרטון.")}</p>
                  <label className={styles.captionOnly}><input type="checkbox" checked={transcribe} onChange={e=>setTranscribe(e.target.checked)}/>
                    {t("להוסיף כתוביות לדיבור. השמע מהקטע יישלח לתמלול ב־OpenAI.")}</label>
                  <div className={styles.trim}><label>{t("התחלה בשניות")}<input type="number" min={0} step="any" max={180} value={clipStart} onChange={e => setClipStart(Number(e.target.value))}/></label>
                  <label>{t("סיום בשניות")}<input type="number" min={0.5} step="any" max={Math.min(180,clipStart+30)} value={clipEnd ?? ""} placeholder={String(clipStart+30)} onChange={e=>setClipEnd(e.target.value ? Number(e.target.value) : undefined)}/></label></div></>}
              </>}
            </div>}
            <details className={styles.moreMedia} onToggle={event => {
              if (!event.currentTarget.open && ["image","video","video_edit"].includes(kind)) setKind("polish");
            }}>
              <summary>{t("יצירת תמונה או סרטון ב-AI")}</summary>
              <div className={styles.videoModes}>
                <button type="button" aria-pressed={kind==="image"} onClick={()=>setKind("image")}>{t("תמונה חדשה")}</button>
                <button type="button" aria-pressed={kind==="video"} onClick={()=>{resetFinish();setKind("video");}}>{t("סרטון חדש")}</button>
                {current.video_url && <button type="button" aria-pressed={kind==="video_edit"} onClick={()=>{resetFinish();setKind("video_edit");}}>{t("לשנות את התוכן בסרטון")}</button>}
              </div>
            </details>
            {videoKind && kind !== "finish" && !allowance?.videos.generation_available ? <p className={styles.quote}>{allowance?.videos.included === 0 ? t("יצירת סרטונים זמינה במינוי בתשלום, אחרי התשלום הראשון. בינתיים אפשר לערוך סרטון משלכם.") : t("יצירת סרטון חדש לא זמינה כרגע. אפשר לערוך סרטון מהספרייה ללא עלות.")}</p> : null}
            {videoKind && selected.length > 1 ? <p>{t("כדי להכין סרטון, בחרו פוסט אחד.")}</p> : null}
            {kind === "finish" || kind === "video_edit" ? <div className={styles.videoOptions}>
              <label htmlFor="campaign-video">{t("בחירת סרטון")}</label><select id="campaign-video" value={assetId || ""} onChange={e => {resetFinish();setAssetId(Number(e.target.value) || undefined);setStart(0);setEnd(undefined);}}>
                <option value="">{t(current.video_asset_id ? "הסרטון של הפוסט" : "לבחור סרטון מהספרייה")}</option>
                {assets.filter(a=>a.kind==="video").map(a => <option key={a.id} value={a.id}>{a.description || t("סרטון {arg_0}", { arg_0: a.id })}</option>)}
              </select>
              {kind === "finish" && mode === "manual" ? <><label htmlFor="campaign-overlay">{t("הכיתוב על הסרטון")}</label><input id="campaign-overlay" value={overlayHeadline} onChange={e => setOverlayHeadline(e.target.value)} maxLength={90} placeholder={t("אפשר להשאיר בלי כיתוב")} /></> : null}
              <div className={styles.trim}><label>{t("התחלה בשניות")}<input type="number" min={0} max={180} step="any" value={start} onChange={e => setStart(Number(e.target.value))} /></label>
              <label>{t("סיום בשניות")}<input type="number" min={0.5} max={180} step="any" value={end ?? ""} placeholder={kind === "video_edit" ? "5" : "30"} onChange={e => setEnd(e.target.value ? Number(e.target.value) : undefined)} /></label></div>
              <Link href="/assets" className={styles.textAction}>{t("להעלות סרטון משלכם")}</Link>
            </div> : null}
            {videoKind ? <div className={styles.videoOptions}>
              {kind === "video" ? <label>{t("אורך הסרטון")}
                <select value={seconds} onChange={e => setSeconds(Number(e.target.value))}>
                  {[5,8,10,15].map(n => <option value={n} key={n}>{t("{arg_0} שניות", {arg_0:n})}</option>)}
                </select></label> : null}
              <label>{t("כיתוב על המסך")}
                <select value={mode} onChange={e => setTitleMode(e.target.value as typeof mode)}>
                  <option value="timed">{t("שלושה כיתובים מתחלפים")}</option>
                  {kind !== "video" ? <option value="manual">{t("כותרת קבועה")}</option> : null}
                  <option value="none">{t("בלי כיתוב")}</option>
                </select>
              </label>
              {mode === "timed" && kind !== "video" ? lines.map((line,i) => <label key={i}>
                {[t("פתיחה"),t("המסר המרכזי"),t("סיום והזמנה לפעולה")][i]}
                <input dir="auto" value={line} required maxLength={42} onChange={e => setTitles(lines.map((l,j) => i === j ? e.target.value : l))}/>
              </label>) : null}
              {segments.length > 0 && <details>
                <summary>{t("בדיקה ותיקון של הכתוביות")}</summary>
                {segments.map((s,i) => <label key={i}>
                  <bdi dir="ltr">{s.start.toFixed(1)} – {s.end.toFixed(1)}</bdi>
                  <input dir="auto" required maxLength={55} value={corrections?.[i] ?? s.text}
                    onChange={e=>setCorrections(segments.map((other,j)=>i===j ? e.target.value : corrections?.[j] ?? other.text))}/>
                </label>)}
              </details>}
              {mode === "timed" ? <label>{t("סגנון הכיתוב")}
                <select value={treatment} onChange={e => setTitleStyle(e.target.value as TitleStyle)}>
                  {kind === "video" ? <option value="auto">{t("לפי סגנון המותג")}</option> : null}
                  <option value="clean">{t("נקי וממורכז")}</option><option value="editorial">{t("עדין בצד המסך")}</option>
                  <option value="block">{t("על רקע צבעוני")}</option><option value="cutout">{t("הדגשה אלכסונית")}</option>
                </select></label> : null}
              <label>{t("מוזיקת רקע")}
                <select value={soundtrack} onChange={e => setMusic(e.target.value as Music)}>
                  {kind === "video" ? <option value="auto">{t("לפי סגנון המותג")}</option> : null}
                  <option value="none">{t("הצליל המקורי בלבד")}</option>
                  <option value="minimal">{t("שקטה")}</option><option value="warm">{t("חמה")}</option>
                  <option value="pulse">{t("קצבית")}</option><option value="bright">{t("קלילה")}</option>
                </select>
              </label>
            </div> : null}
            {kind !== "layout" && kind !== "finish" ? <><label htmlFor="campaign-instruction">{t("כתבו לנו במילים שלכם")}</label><textarea id="campaign-instruction" value={instruction} onChange={e => setInstruction(e.target.value)} maxLength={200} placeholder={kind==="polish" ? t("מה חשוב שיבחינו בו בצילום? (לא חובה)") : t("למשל, פחות רשמי ולשים את המוצר במרכז")} />
            {kind === "text" ? <div className={styles.suggestions}>{["קצר יותר", "יותר חם", "עם שאלה ללקוחות"].map(label => <button key={label} type="button" onClick={() => setInstruction(label)}>{t(label)}</button>)}</div> : null}</> : kind === "layout" ? <p>{t("ננסה קומפוזיציה אחרת בסגנון של העסק, עם אותה תמונה.")}</p> : null}
            <p className={styles.quote}>{kind === "polish" ? t("ננתח את התמונות שבחרתם או פריימים מהסרטון בעזרת AI. העריכה לא מנצלת את מכסת התמונות והסרטונים.") : kind === "finish" ? t("חיתוך הסרטון והוספת הכיתוב בסגנון שלכם לא משתמשים במכסת היצירה.") : kind === "video" ? t("סרטון אחד מהמכסה. אפשר לשנות כיתובים ומוזיקה אחר כך ללא עלות.") : kind === "video_edit" ? t("סרטון אחד מהמכסה · קטע של עד 5 שניות") : kind === "image" ? t("עד {arg_0} תמונות מהמכסה ל־{arg_1} פוסטים", { arg_0: selected.length, arg_1: selected.length }) : t("השינוי הזה לא משתמש במכסת התמונות והסרטונים.")}</p>
            <button type="submit" className={styles.primary} disabled={!mayCreate}>{kind==="polish" ? t("להציע עריכה לצילום שלי") : t("להכין גרסה חדשה")}</button>
            {(kind === "video" || kind === "video_edit") && !allowance?.videos.generation_available ? <button type="button" className={styles.textAction} onClick={() => {resetFinish(); setKind("finish");}}>{t("להשתמש בסרטון שכבר יש לכם")}</button> : null}
            {kind === "image" && !allowance?.images.generation_available ? <Link href="/assets" className={styles.textAction}>{t("לבחור תמונה שכבר יש לכם")}</Link> : null}
          </form>}
        </div>
      </section> : null}
      {history.some(r => r.state === "kept") ? <div className={styles.history}><h2>{t("גרסאות ששמרתם")}</h2>{history.filter(r => r.state === "kept").map(r => <div key={r.id}><span dir="auto">{r.items.map(i => i.original.title).join(" · ")} — {r.instruction || t(REVISION_LABEL[r.kind])}</span><button disabled={busy || changing || reviewing} onClick={() => void decide(r, "undo")}>{t("לחזור לגרסה הקודמת")}</button></div>)}</div> : null}
    </> : null}
  </div>;
}
