from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, delete, event, select
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    # "" for an account opened with Google that never set a password (the column predates
    # Google sign-in and is NOT NULL in existing SQLite files, so empty stands in for NULL).
    # An empty hash never verifies: see security.verify_password.
    password_hash: Mapped[str] = mapped_column(String(255), default="")
    full_name: Mapped[str] = mapped_column(String(255))
    # Google's stable account id (the ID token's `sub`), set on the first "להמשיך עם Google".
    # Sign-in matches on it first, so a later change of the Google address still finds the
    # account. Unique; NULL for password-only accounts. See routers/auth.google_callback.
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    # Sessions carry this number (the token's `ep`); raising it signs out every session
    # issued before. Raised when a password changes and when a Google identity takes over
    # an email-only account (routers/auth._google_user).
    session_epoch: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # The free first month (docs/onboarding-v2.md, Revision 7 B). Account-level, not
    # per business: the trial is what the owner signed up for, and a second business does
    # not restart it. Set at signup (and by from-draft for older accounts); NULL on rows
    # from before the trial existed, which /trial reads as "started when the account did".
    trial_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # When the first-entry welcome was seen or skipped. Server-side so a second device or
    # a cleared browser does not show it again.
    welcomed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # What the journey cannot read from other rows: when the plan and the results were
    # last opened. {"plan_seen_at": iso, "plan_last_seen_at": iso, ...}. See routers/trial.py.
    trial_events_json: Mapped[str] = mapped_column(Text, default="{}")
    # The backoffice (routers/admin.py; DEPLOY.md, "Backoffice").
    # Last authenticated request, written at most once an hour per user (deps.get_current_user).
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    # Suspended by the owner: sign-in (password and Google) and every authenticated call
    # answer 403 `account_suspended`; the data stays. NULL = active.
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    suspended_reason: Mapped[str] = mapped_column(String(300), default="")
    # A friend's account: never asked to pay, never locked by BILLING_ENFORCE (services/billing.py).
    billing_exempt: Mapped[bool] = mapped_column(Boolean, default=False)

    businesses: Mapped[list["Business"]] = relationship(back_populates="owner")

    @property
    def has_password(self) -> bool:
        return bool(self.password_hash)

    @property
    def google_linked(self) -> bool:
        return bool(self.google_sub)


class Business(Base):
    __tablename__ = "businesses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    website_url: Mapped[str] = mapped_column(String(500), default="")
    business_type: Mapped[str] = mapped_column(String(120), default="")
    offerings: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str] = mapped_column(String(255), default="")
    presence_type: Mapped[str] = mapped_column(String(40), default="brick_and_mortar")
    # "products" | "services" | "both". This forks the diagnostics, the goals and the
    # whole plan engine, so it earns a real column rather than another key in the
    # scraped-profile blob. Existing rows default to "products" (see migrate_db).
    business_model: Mapped[str] = mapped_column(String(20), default="products")
    social_links_json: Mapped[str] = mapped_column(Text, default="{}")
    monthly_budget_ils: Mapped[int] = mapped_column(Integer, default=0)
    competitors_json: Mapped[str] = mapped_column(Text, default="[]")
    # Up to five other Instagram usernames (competitors or peers) whose public posts feed
    # the monthly inspiration brief via Business Discovery. Normalised in
    # services/instagram_signal.normalize_handles: no "@", lowercase, IG charset.
    instagram_handles_json: Mapped[str] = mapped_column(Text, default="[]")
    primary_goal: Mapped[str] = mapped_column(String(40), default="")
    scraped_profile_json: Mapped[str] = mapped_column(Text, default="")
    generate_state_json: Mapped[str] = mapped_column(Text, default="")
    onboarding_complete: Mapped[int] = mapped_column(Integer, default=0)
    # The WhatsApp tracked link (services/whatsapp.py). E.164 with the plus, e.g.
    # "+972501234567"; NULL until the owner sets it. The default text is what the customer's
    # message starts with — every link appends its own short source code to it.
    whatsapp_number_e164: Mapped[str | None] = mapped_column(String(20), nullable=True, default=None)
    whatsapp_default_text_he: Mapped[str] = mapped_column(Text, default="")
    # The business's Design DNA (docs/design-dna.md, the `brand_dna` contract): its type
    # pair, colours, compositions, motif, signature and photo direction. "" until built
    # (services/design_dna.py, at the end of the site scan or on the first read).
    brand_dna_json: Mapped[str] = mapped_column(Text, default="")
    # The same-origin copy of the business's logo and what its pixels say (colours, the
    # ground it reads on): services/brand_logo.py. "" until the logo is fetched.
    brand_logo_json: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    owner: Mapped[User] = relationship(back_populates="businesses")
    strategies: Mapped[list["Strategy"]] = relationship(back_populates="business")
    integrations: Mapped[list["Integration"]] = relationship(back_populates="business")
    snapshots: Mapped[list["PerformanceSnapshot"]] = relationship(back_populates="business")
    recommendations: Mapped[list["Recommendation"]] = relationship(back_populates="business")
    service_reports: Mapped[list["ServiceReport"]] = relationship(back_populates="business")
    webhooks: Mapped[list["WebhookEndpoint"]] = relationship(back_populates="business")
    assets: Mapped[list["Asset"]] = relationship(back_populates="business")
    audiences: Mapped[list["Audience"]] = relationship(back_populates="business")


class Strategy(Base):
    __tablename__ = "strategies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    usp_json: Mapped[str] = mapped_column(Text, default="")
    calendar_json: Mapped[str] = mapped_column(Text, default="")
    roadmap_json: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    business: Mapped[Business] = relationship(back_populates="strategies")

    __table_args__ = (UniqueConstraint("business_id", "year", "month", name="uq_strategy_month"),)


class Integration(Base):
    __tablename__ = "integrations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    provider: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(40), default="pending")
    external_id: Mapped[str] = mapped_column(String(255), default="")
    display_name: Mapped[str] = mapped_column(String(255), default="")
    access_token_enc: Mapped[str] = mapped_column(Text, default="")
    refresh_token_enc: Mapped[str] = mapped_column(Text, default="")
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    extra_json: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    business: Mapped[Business] = relationship(back_populates="integrations")

    __table_args__ = (UniqueConstraint("business_id", "provider", name="uq_integration_provider"),)


class WebhookDelivery(Base):
    """One row per delivery attempt, so a failing endpoint is diagnosable."""

    __tablename__ = "webhook_deliveries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    endpoint_id: Mapped[int] = mapped_column(ForeignKey("webhook_endpoints.id"), index=True)
    event: Mapped[str] = mapped_column(String(60), default="")
    url: Mapped[str] = mapped_column(String(800), default="")
    ok: Mapped[int] = mapped_column(Integer, default=0)
    status_code: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PerformanceSnapshot(Base):
    __tablename__ = "performance_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    period_start: Mapped[str] = mapped_column(String(20))
    period_end: Mapped[str] = mapped_column(String(20))
    ga4_json: Mapped[str] = mapped_column(Text, default="")
    meta_json: Mapped[str] = mapped_column(Text, default="")
    diagnostic_json: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    business: Mapped[Business] = relationship(back_populates="snapshots")


class AnalysisJob(Base):
    """Interpret one saved source read, independently of the owner's open browser.

    Separate from the single month/post GenerationJob, so connecting an account never
    cancels or waits for content generation. Deleted with its business like other rows.
    """
    __tablename__ = "analysis_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("performance_snapshots.id"), unique=True)
    context_key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    worker_token: Mapped[str] = mapped_column(String(64), default="")
    available_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class InstagramPost(Base):
    """One of the business's own Instagram posts, with the latest numbers Meta gave us.

    Upserted on every performance sync (keyed by Meta's media id), so ranking can look
    across more than the last 20 posts and a post keeps its numbers after it scrolls out
    of the sync window. A metric Meta did not return is NULL — never 0 — and the reason
    is in `metric_errors_json`.
    """

    __tablename__ = "instagram_posts"

    # Account provenance and per-metric captured Story dates. Additive for legacy rows.
    instagram_id: Mapped[str] = mapped_column(String(64), default="")
    insights_json: Mapped[str] = mapped_column(Text, default="{}")
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    media_id: Mapped[str] = mapped_column(String(64))
    caption: Mapped[str] = mapped_column(Text, default="")
    # IMAGE | VIDEO | CAROUSEL_ALBUM
    media_type: Mapped[str] = mapped_column(String(40), default="")
    # FEED | REELS | STORY | AD ("" when Meta did not say)
    media_product_type: Mapped[str] = mapped_column(String(40), default="")
    permalink: Mapped[str] = mapped_column(String(500), default="")
    media_url: Mapped[str] = mapped_column(Text, default="")
    thumbnail_url: Mapped[str] = mapped_column(Text, default="")
    posted_at: Mapped[str] = mapped_column(String(40), default="")
    like_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comments_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    views: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reach: Mapped[int | None] = mapped_column(Integer, nullable=True)
    saved: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shares: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metric_errors_json: Mapped[str] = mapped_column(Text, default="{}")
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("business_id", "media_id", name="uq_instagram_post_media"),)


class InspirationBrief(Base):
    """The monthly pattern brief distilled from own-top and competitor-top posts.

    `brief_json` is the model's output (see INSPIRATION_BRIEF_SCHEMA); `sources_json` is
    exactly what it was given — own posts, competitor posts and per-handle errors — so
    every pattern it cites can be traced back to a real post.
    """

    __tablename__ = "inspiration_briefs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    brief_json: Mapped[str] = mapped_column(Text, default="{}")
    sources_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (UniqueConstraint("business_id", "year", "month", name="uq_inspiration_brief_month"),)


class HashtagQuery(Base):
    """One Hashtag Search lookup, kept to respect Meta's 30-unique-tags-per-7-days cap.

    The cap is per Instagram account, so rows are keyed by `instagram_id` (the connected
    IG user), not only by business.
    """

    __tablename__ = "hashtag_queries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    instagram_id: Mapped[str] = mapped_column(String(64), index=True)
    hashtag: Mapped[str] = mapped_column(String(120))
    hashtag_id: Mapped[str] = mapped_column(String(64), default="")
    queried_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ServiceReport(Base):
    """Owner-reported monthly outcomes, separate from provider/link observations."""
    __tablename__ = "service_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    month: Mapped[str] = mapped_column(String(7))
    inquiries: Mapped[int | None] = mapped_column(Integer, nullable=True)
    suitable: Mapped[int | None] = mapped_column(Integer, nullable=True)
    clients_won: Mapped[int | None] = mapped_column(Integer, nullable=True)
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fit_criterion: Mapped[str] = mapped_column(Text, default="")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    business: Mapped[Business] = relationship(back_populates="service_reports")
    __table_args__ = (UniqueConstraint("business_id", "month", name="uq_service_report_month"),)


class Recommendation(Base):
    __tablename__ = "recommendations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    week_of: Mapped[str] = mapped_column(String(20))
    suggestions_json: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    business: Mapped[Business] = relationship(back_populates="recommendations")


class Asset(Base):
    """A photo or short video the business supplied, ready to be matched to a post.

    Files live in the same per-business media folder as generated cards — so the
    existing auth-gated /media/{business_id}/{filename} route serves them unchanged —
    and are prefixed `asset-` so a card and a source photo are distinguishable on disk.
    """

    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    # "image" | "video"
    kind: Mapped[str] = mapped_column(String(20), default="image")
    mime: Mapped[str] = mapped_column(String(120), default="")
    # "upload" | "url" | "site"
    source: Mapped[str] = mapped_column(String(20), default="upload")
    source_url: Mapped[str] = mapped_column(String(1000), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    business: Mapped[Business] = relationship(back_populates="assets")


class MediaAllowance(Base):
    """Account-level, atomic media counters. Shared by every business of the account."""

    __tablename__ = "media_allowances"
    __table_args__ = (UniqueConstraint("user_id", "kind", "period_start"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    period_start: Mapped[datetime] = mapped_column(DateTime)
    period_end: Mapped[datetime] = mapped_column(DateTime)
    used: Mapped[int] = mapped_column(Integer, default=0)
    reserved: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    # Integer millionths of USD; conservative reservations are not provider invoices.
    committed_microusd: Mapped[int] = mapped_column(Integer, default=0)
    reserved_microusd: Mapped[int] = mapped_column(Integer, default=0)


class MediaAttempt(Base):
    """One durable provider reservation; failures survive a post transaction rollback."""

    __tablename__ = "media_attempts"
    __table_args__ = (UniqueConstraint("user_id", "request_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # Attribution only: deleting a workspace must not replenish account allowance.
    workspace_id: Mapped[int] = mapped_column(Integer)
    campaign_month: Mapped[str] = mapped_column(String(7), default="")
    post_uid: Mapped[str] = mapped_column(String(80), default="")
    operation: Mapped[str] = mapped_column(String(32), default="")
    basis: Mapped[str] = mapped_column(String(16), default="")
    # Output includes reasoning. Duration is billable seconds (source + output for edits).
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    seconds: Mapped[int] = mapped_column(Integer, default=0)
    allowance_id: Mapped[int] = mapped_column(ForeignKey("media_allowances.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(10))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(20), default="reserved")
    reserved_microusd: Mapped[int] = mapped_column(Integer)
    cost_microusd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    provider_ref: Mapped[str] = mapped_column(String(150), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ImageUsage(Base):
    """One image-model call made for a business's post, and what it cost (estimated).

    Every attempt is a row, refusals and errors included, so a fallback is visible: a
    Muse refusal (not billed) followed by the Nano Banana 2 image that replaced it. The
    cost is the list price from docs/image-models.md (services/image_usage.py), not an
    invoice line.
    """

    __tablename__ = "image_usage"

    attempt_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    post_uid: Mapped[str] = mapped_column(String(40), default="")
    # "generate" | "edit"
    task: Mapped[str] = mapped_column(String(20), default="generate")
    # "muse" | "gemini"
    provider: Mapped[str] = mapped_column(String(20), default="")
    model: Mapped[str] = mapped_column(String(80), default="")
    image_size: Mapped[str] = mapped_column(String(10), default="")
    # "ok" | "refused" | "error" | "timeout"
    outcome: Mapped[str] = mapped_column(String(20), default="ok")
    # Why this attempt happened instead of the preferred one ("" for the first try).
    fallback_reason: Mapped[str] = mapped_column(Text, default="")
    est_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ModelUsage(Base):
    """One text-model call (Gemini, through services/gemini.generate_json) made for a
    business, with its token counts and an estimated cost (services/model_usage.py).

    Only token counts and the model name: never the prompt, the answer or the key. Calls
    with no signed-in owner behind them (the anonymous landing preview, /start before
    signup) belong to no account and are not logged. Image calls are in `image_usage`.
    """

    __tablename__ = "model_usage"

    attempt_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    model: Mapped[str] = mapped_column(String(80), default="")
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    thinking_tokens: Mapped[int] = mapped_column(Integer, default=0)
    est_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class PhotoAnalysis(Base):
    """Where a post photo's subject is and where text may sit (services/photo_analysis.py).

    One cheap vision call per photo, cached by the photo's content hash, so the same photo
    is never analysed twice for a business (a month reuses photos; an edit is a new file).
    """

    __tablename__ = "photo_analyses"
    __table_args__ = (UniqueConstraint("business_id", "content_hash", name="uq_photo_analysis_hash"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    # sha256 of the image bytes.
    content_hash: Mapped[str] = mapped_column(String(64))
    # {subject{x,y,w,h}, focal{x,y}, safe_area{x,y,w,h} | null}, all 0-1 of the photo.
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    model: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Audience(Base):
    """One audience segment the business defines once and reuses everywhere.

    A plan that never names *who* it is for produces content addressed to nobody, and a
    post that cannot say who it targets cannot be measured per audience. So the segment
    lives here — with the shape a shop needs (buyer segments) and a service business
    needs (client types) — and each planned post carries `audience_id`/`audience_name`
    into the roadmap JSON, where the per-post GA4/Meta attribution already lives.

    `is_primary` is an int because SQLite has no boolean and existing tables use 0/1;
    exactly one row per business may carry it (enforced by the router).
    """

    __tablename__ = "audiences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    # One line the owner reads in a list; `description` carries the longer reasoning.
    summary: Mapped[str] = mapped_column(String(500), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    # JSON lists: what they want / why they buy, and where they spend time or how they
    # find the business. Stored as text, parsed in services/audiences.py.
    needs_json: Mapped[str] = mapped_column(Text, default="[]")
    where_json: Mapped[str] = mapped_column(Text, default="[]")
    # JSON object: interests, keyword themes, age range, gender, geo.
    targeting_json: Mapped[str] = mapped_column(Text, default="{}")
    # "primary" | "secondary" — the label. `is_primary` is the enforced single flag.
    priority: Mapped[str] = mapped_column(String(20), default="secondary")
    # "generated" | "manual". Regeneration replaces the generated set and never a manual.
    source: Mapped[str] = mapped_column(String(20), default="manual")
    is_primary: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    business: Mapped[Business] = relationship(back_populates="audiences")


class WebhookEndpoint(Base):
    __tablename__ = "webhook_endpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    url: Mapped[str] = mapped_column(String(800))
    secret: Mapped[str] = mapped_column(String(255))
    events: Mapped[str] = mapped_column(String(255), default="recommendations,strategy")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    business: Mapped[Business] = relationship(back_populates="webhooks")


class ResearchRun(Base):
    """One run of the ongoing research engine for one business (services/research.py).

    `findings_json` is everything the sources returned, each finding sourced and dated;
    `insights_json` is what the strategy model concluded from exactly those findings
    (every insight cites finding ids that exist in the same row); `sources_json` is the
    per-source status — ok / empty / not connected / error — with what would unlock it.
    Kept per run rather than upserted, so the next run can diff competitor sites and
    search phrases against the previous one, and the history shows what changed when.
    """

    __tablename__ = "research_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    # ISO week the run belongs to, e.g. "2026-W39" (the weekly job runs once per week).
    period: Mapped[str] = mapped_column(String(20), default="")
    # "manual" (the owner pressed the button; rate-limited) | "scheduled" (weekly job).
    trigger: Mapped[str] = mapped_column(String(20), default="manual")
    # "done" | "insights_failed" (findings stored, the model call failed or was skipped).
    status: Mapped[str] = mapped_column(String(30), default="done")
    findings_json: Mapped[str] = mapped_column(Text, default="{}")
    insights_json: Mapped[str] = mapped_column(Text, default="[]")
    sources_json: Mapped[str] = mapped_column(Text, default="{}")
    model: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class WhatsappLink(Base):
    """One short tracked link, /r/{code}, that redirects to wa.me with a prefilled message.

    One row per (business, source): the Instagram bio, a story, the Google card, or one
    post. `source_key` is what the owner's results group by; the code is what goes out in
    public. The message text is resolved at redirect time (the link's own text, else the
    business default), so editing the default updates every link already posted.
    """

    __tablename__ = "whatsapp_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    # e.g. "default", "ig-bio", "story", "gbp", "ig-post-202610-3"
    source_key: Mapped[str] = mapped_column(String(64))
    label_he: Mapped[str] = mapped_column(String(255), default="")
    # Empty = use the business's default text.
    prefilled_text_he: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("business_id", "source_key", name="uq_whatsapp_link_source"),)


class WhatsappClick(Base):
    """A daily counter of clicks on one link, split by a coarse device bucket.

    Deliberately not an event log: no IP address, no full user agent, no timestamp finer
    than the day and nothing that identifies who clicked. Preview crawlers and bots are
    never counted (services/whatsapp.is_bot). `business_id` is carried so account
    deletion (services/account_deletion.py) removes these rows with the business.
    """

    __tablename__ = "whatsapp_clicks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    link_id: Mapped[int] = mapped_column(ForeignKey("whatsapp_links.id"), index=True)
    # Israel's calendar day, "YYYY-MM-DD".
    day: Mapped[str] = mapped_column(String(10))
    # "instagram" | "facebook" | "ios" | "android" | "desktop" | "other"
    ua_family: Mapped[str] = mapped_column(String(20), default="other")
    count: Mapped[int] = mapped_column(Integer, default=0)

    __table_args__ = (UniqueConstraint("link_id", "day", "ua_family", name="uq_whatsapp_click_bucket"),)


class GenerationJob(Base):
    """The month being built for one business, in the background (services/generation_jobs.py).

    One row per business (the unique constraint is the "one job per business" guard): the
    row is claimed with a compare-and-set on `status`/`heartbeat_at`, so a double click, a
    second tab or a second API process never starts a second writer. The month's own
    progress stays in `Business.generate_state_json` (the stage machine in
    services/strategy.py); this row says who is running it, since when, and how it ended.
    """

    __tablename__ = "generation_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), unique=True, index=True)
    # "first_month" (/onboarding/generate) | "next_month" (/strategy/next-month).
    kind: Mapped[str] = mapped_column(String(20), default="first_month")
    # "running" | "failed" | "done".
    status: Mapped[str] = mapped_column(String(20), default="running")
    # Changes on every claim; a worker whose token is no longer the row's stops writing.
    token: Mapped[str] = mapped_column(String(40), default="")
    year: Mapped[int] = mapped_column(Integer, default=0)
    month: Mapped[int] = mapped_column(Integer, default=0)
    # Shown to the owner when the job stopped; the raw error is kept in `error_detail`.
    error_he: Mapped[str] = mapped_column(Text, default="")
    error_detail: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # The last time a stage finished (or the job started): what "updated" means to the owner.
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Ticked every few seconds by the process running the job, also mid-stage. A running
    # job whose heartbeat went quiet belongs to a process that is gone, and is resumed.
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)


class CampaignRevision(Base):
    """An owner's proposed creative changes, never a replacement until explicitly kept.

    strategy_id is attribution rather than a parent FK: business deletion owns cleanup.
    Each snapshot carries a stable post uid and a hash checked again on keep/undo.
    """
    __tablename__ = "campaign_revisions"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    strategy_id: Mapped[int] = mapped_column(Integer, index=True)
    request_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(20))
    instruction: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[str] = mapped_column(String(20), default="working")
    items_json: Mapped[str] = mapped_column(Text, default="[]")
    options_json: Mapped[str] = mapped_column(Text, default="{}")
    error_he: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    __table_args__ = (UniqueConstraint("business_id", "request_id", name="uq_campaign_request"),)


class ImageJob(Base):
    """The images being prepared for one business's posts (services/image_jobs.py, #123).

    One row per business, and a lease lock: the row is claimed with a compare-and-set
    (`status != running` or `lease_until` passed), so a second tab, a second request or a
    second API process joins the running job instead of paying for the same images
    again. `items_json` is the queue of this run, one entry per post; every change to it
    or to `status` bumps `version`, and is written only if `version` is still the one read.
    A worker that dies stops renewing `lease_until`, and the next claim takes over.
    """

    __tablename__ = "image_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), unique=True, index=True)
    # "idle" (never ran) | "running" | "done" | "failed".
    status: Mapped[str] = mapped_column(String(20), default="idle")
    # Changes on every claim; a worker whose token is no longer the row's writes nothing.
    token: Mapped[str] = mapped_column(String(40), default="")
    version: Mapped[int] = mapped_column(Integer, default=0)
    # [{id, uid, index, strategy_id, source, state, action, error_he, attempts, ...}]
    items_json: Mapped[str] = mapped_column(Text, default="[]")
    error_he: Mapped[str] = mapped_column(Text, default="")
    # Renewed every few seconds by the process running the job, also mid-image.
    lease_until: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)


class Subscription(Base):
    """The account's paid subscription (routers/billing.py, docs/billing.md).

    One row per user: the subscription that currently counts. Subscribing again (after a
    cancellation) replaces the provider id on the same row; the payments keep their own
    history. Every field is copied from what PayPal itself returned (a subscription fetched
    server-side, or a webhook whose signature PayPal verified), never from the browser.
    """

    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, index=True)
    provider: Mapped[str] = mapped_column(String(20), default="paypal")
    # PayPal's subscription id ("I-…").
    provider_subscription_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    plan_id: Mapped[str] = mapped_column(String(64), default="")
    # PayPal's own status: APPROVAL_PENDING | APPROVED | ACTIVE | SUSPENDED | CANCELLED | EXPIRED.
    status: Mapped[str] = mapped_column(String(20), default="APPROVAL_PENDING")
    # PayPal's billing_info.next_billing_time. Kept after a cancellation: it is then the end
    # of the period already paid for ("paid through").
    next_billing_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    # BILLING.SUBSCRIPTION.PAYMENT.FAILED; cleared by the next completed payment.
    payment_failed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)


class Payment(Base):
    """A completed payment (PayPal's PAYMENT.SALE.COMPLETED), stored once per sale id.

    Kept so that Israeli tax invoices can be issued later by an invoicing service (Morning /
    Green Invoice or iCount): `invoice_ref` is that service's document id, NULL until the
    integration exists. PayPal does not issue Israeli tax invoices. See docs/billing.md.
    """

    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    provider: Mapped[str] = mapped_column(String(20), default="paypal")
    # Captured at webhook ingestion. Switching environments cannot promote test sales.
    live: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # PayPal's sale id: the idempotency key (a webhook delivered twice is stored once).
    provider_payment_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    provider_subscription_id: Mapped[str] = mapped_column(String(64), default="")
    # The decimal string exactly as PayPal sent it ("99.00"), never a float.
    amount: Mapped[str] = mapped_column(String(20), default="")
    currency: Mapped[str] = mapped_column(String(3), default="ILS")
    paid_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # PayPal's sale state ("completed").
    raw_status: Mapped[str] = mapped_column(String(40), default="")
    # TODO(invoicing): the tax invoice's id in the invoicing service, once it exists.
    invoice_ref: Mapped[str | None] = mapped_column(String(120), nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PasswordResetToken(Base):
    """A one-time password reset link made in the backoffice (services/password_reset.py).

    Only the SHA-256 of the token is stored; the token itself is returned once, to the
    owner who made the link, and never logged. Valid for 24 hours, used at most once, and
    a newer link for the same account revokes every older unused one. Keyed by `user_id`,
    so account deletion removes these rows with the account.
    """

    __tablename__ = "password_reset_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)


class SupportTicket(Base):
    """Private account support; UUIDs prevent late workers reaching reused account rows."""
    __tablename__ = "support_tickets"
    __table_args__ = (UniqueConstraint("user_id", "client_ref"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    client_ref: Mapped[str] = mapped_column(String(36))
    category: Mapped[str] = mapped_column(String(24), default="other")
    page: Mapped[str] = mapped_column(String(40), default="")
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    ai_status: Mapped[str] = mapped_column(String(20), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class SupportMessage(Base):
    __tablename__ = "support_messages"
    __table_args__ = (UniqueConstraint("ticket_id", "client_ref"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    ticket_id: Mapped[str] = mapped_column(ForeignKey("support_tickets.id"), index=True)
    # Kept on every child too: the existing deletion/sweep handles all support content.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    client_ref: Mapped[str | None] = mapped_column(String(36), nullable=True)
    role: Mapped[str] = mapped_column(String(20))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FeedbackEvidence(Base):
    __tablename__ = "feedback_evidence"

    ticket_id: Mapped[str] = mapped_column(ForeignKey("support_tickets.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    screenshot: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    board_state: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    board_item_id: Mapped[str | None] = mapped_column(String(100), nullable=True)


class AdminAudit(Base):
    """Every backoffice action: who (admin user id), what, on which account, when.

    Deliberately no foreign keys and no `user_id` column: an entry outlives the account it
    is about (the record that an account was deleted must survive the deletion), and it
    holds ids and an action name only, never an email, a name, a password, a token or any
    business content. `details_json` is a small, fixed set of non-sensitive facts per
    action (routers/admin.py). services/account_deletion.KEPT_AFTER_DELETION names this table.
    """

    __tablename__ = "admin_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admin_user_id: Mapped[int] = mapped_column(Integer, index=True)
    # reset_link | sign_out_everywhere | suspend | reactivate | delete | billing_exempt
    action: Mapped[str] = mapped_column(String(40))
    target_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    details_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


# --- ids that come back ---------------------------------------------------------------
#
# SQLite hands out the highest free rowid again (these tables have no AUTOINCREMENT), so a
# business or a user created after a deletion can get a deleted one's id. Anything still
# keyed by that id — a month a background build wrote while the account was being deleted,
# or a row from before services/account_deletion.py existed — would silently become the
# new owner's: an old plan, an old token. A row that was just inserted has no children by
# definition, so whatever already points at its id is a leftover, and goes (children
# first). services/account_deletion.py also sweeps rows whose parent is gone.


def business_scoped_tables():
    """Every table keyed by `business_id`, children before parents (businesses excluded)."""
    return [t for t in reversed(Base.metadata.sorted_tables) if t.name != "businesses" and "business_id" in t.c]


def user_scoped_tables():
    """Every table keyed by `user_id`, children before parents (users excluded)."""
    return [t for t in reversed(Base.metadata.sorted_tables) if t.name != "users" and "user_id" in t.c]


def purge_business_rows(connection, business_ids) -> dict[str, int]:
    """Delete every row keyed by these business ids (not the businesses themselves)."""
    ids = list(business_ids)
    counts: dict[str, int] = {}
    if not ids:
        return counts
    endpoints = WebhookEndpoint.__table__
    deliveries = WebhookDelivery.__table__
    result = connection.execute(
        delete(deliveries).where(
            deliveries.c.endpoint_id.in_(select(endpoints.c.id).where(endpoints.c.business_id.in_(ids)))
        )
    )
    counts["webhook_deliveries"] = result.rowcount or 0
    for table in business_scoped_tables():
        result = connection.execute(delete(table).where(table.c.business_id.in_(ids)))
        counts[table.name] = result.rowcount or 0
    return counts


@event.listens_for(Business, "after_insert")
def _new_business_starts_clean(mapper, connection, target) -> None:  # noqa: ARG001
    purge_business_rows(connection, [target.id])


@event.listens_for(User, "after_insert")
def _new_user_starts_clean(mapper, connection, target) -> None:  # noqa: ARG001
    businesses = Business.__table__
    stale = [row[0] for row in connection.execute(select(businesses.c.id).where(businesses.c.user_id == target.id))]
    purge_business_rows(connection, stale)
    for table in user_scoped_tables():  # `businesses` is one of these, after its children
        connection.execute(delete(table).where(table.c.user_id == target.id))
