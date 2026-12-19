import { api, type RoadmapPost, type StrategyPayload } from "@/lib/api";

export type RevisionKind = "polish" | "text" | "layout" | "image" | "video" | "video_edit" | "finish";
/** `seconds`: a new generated clip's length (3-15 s, default 5; the server checks the model's maximum). */
export type Music = "auto" | "none" | "warm" | "minimal" | "pulse" | "bright";
export type TitleStyle = "auto" | "clean" | "editorial" | "block" | "cutout";
export type VideoOptions = { inspiration_id?: number; transcribe?: boolean; subtitles?: string[]; caption_only?: boolean; directed?: boolean; music?: Music; titles?: string[]; title_style?: TitleStyle; asset_id?: number; start?: number; end?: number; overlay_png?: string; overlay_headline?: string; seconds?: number };
export type CampaignRevision = {
  id: string; strategy_id: number; kind: RevisionKind; instruction: string;
  state: "working" | "ready" | "failed" | "kept" | "undone" | "discarded";
  created_at: string; error: string;
  items: { uid: string; original: RoadmapPost; proposal: RoadmapPost | null; state: string; error: string }[];
};
export function protectedPost(post: RoadmapPost) {
  return Boolean(post.published_at || post.published_url || post.scheduled_for || post.approval_status === "approved");
}
export function supportsLayout(post: RoadmapPost) {
  return !post.video_url && post.has_overlay !== false && post.design?.text_mode !== "photo_only";
}
export const campaignEndpoints = {
  history: () => api<{ revisions: CampaignRevision[] }>("/campaign/revisions"),
  create: (post_uids: string[], kind: RevisionKind, instruction: string, request_id: string, options: VideoOptions = {}) =>
    api<CampaignRevision>("/campaign/revisions", { method: "POST", body: JSON.stringify({ post_uids, kind, instruction, request_id, options }) }),
  get: (id: string) => api<CampaignRevision>(`/campaign/revisions/${id}`),
  choose: (id: string, action: "keep" | "undo" | "discard") =>
    api<{ revision: CampaignRevision; strategy?: StrategyPayload }>(`/campaign/revisions/${id}/${action}`, { method: "POST" }),
};
