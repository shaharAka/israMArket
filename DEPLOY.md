# Deploying IsraMarket

Read this before picking a host. The architecture constrains where this can run.

## The constraint that decides everything

**The API is stateful.** It keeps its data in SQLite (`api/data/isramarket.db`) and
writes every generated card image to `api/data/generated/`. Both live on the same
filesystem.

That means:

- **One instance only.** Two API containers cannot share a SQLite file safely over a
  network volume. Do not put this behind an autoscaling group.
- **The volume is the product.** If `api/data` is ephemeral, every restart destroys
  customer accounts, strategies and artwork.
- **Serverless does not work as-is.** Vercel/Lambda-style hosting gives you an
  ephemeral, per-invocation filesystem. The web tier can go there; the API cannot
  without first moving to Postgres and object storage.

If you need more than one instance, the migration order is: Postgres for the database,
then S3-compatible object storage for `generated/`, then the API becomes stateless.

## Recommended first deployment

On Google Cloud (one e2-medium VM in me-west1, Caddy HTTPS, Secret Manager, nightly GCS
backups), follow [`deploy/gcp/README.md`](deploy/gcp/README.md). The generic version:

One small VM running `docker-compose.yml`. Only the web tier publishes a port.

```bash
cp .env.example .env
# Fill in .env — see below.
docker compose up -d --build
```

`docker-compose.yml` deliberately keeps the API off the public network. That is not
cosmetic: the rate limiter trusts `X-Forwarded-For` (correct behind the Next.js proxy,
spoofable if the API is directly reachable), and the API's own docs are disabled in
production but it still has no TLS of its own.

## Required environment

| Variable | Why it matters |
|---|---|
| `JWT_SECRET` | Signs sessions. **The API refuses to boot with the default when `ENVIRONMENT=production`.** |
| `TOKEN_ENCRYPTION_KEY` | Encrypts stored GA4/Meta OAuth tokens. Without it the key is derived from `JWT_SECRET` — acceptable only because a real `JWT_SECRET` is now mandatory. Rotating `JWT_SECRET` without setting this will make existing stored tokens undecryptable. |
| `OPENAI_API_KEY` | Text/vision workloads when `TEXT_PROVIDER=openai` or `POST_MODEL=openai`. Store in Secret Manager as `openai-api-key`. |
| `TEXT_PROVIDER` | `openai`: Luna Low for fast tasks, Sol for deeper tasks. `gemini`: original text slots for rollback. |
| `GEMINI_API_KEY` | Image/video generation and the Gemini text rollback route. |
| `WEB_ORIGIN` | Must be the browser-facing origin **including scheme**. It is used for OAuth redirects *and* the CSRF origin check, so a mismatch makes the connect buttons fail. |
| `API_ORIGIN` | Where the web tier proxies (`web/app/backend`). Not used for OAuth any more. |
| `OAUTH_REDIRECT_BASE` | Optional. Base of every OAuth redirect URI (Google sign-in, GA4, Meta). Blank means `{WEB_ORIGIN}/backend`, so the registered URIs are `{WEB_ORIGIN}/backend/auth/google/callback`, `/backend/integrations/ga4/callback` and `/backend/integrations/meta/callback`. See `deploy/gcp/google-oauth.md`. |
| `PUBLIC_BASE_URL` | Optional. The origin printed on every WhatsApp tracked link, `{PUBLIC_BASE_URL}/r/{code}`. Blank means `WEB_ORIGIN`: only the web tier is public, and `web/app/r/[code]/route.ts` forwards `/r/{code}` to the API (not `API_ORIGIN`, which is an internal address in this compose file). **Set the final domain before owners post links**: a link already in an Instagram bio keeps pointing at the old origin. |

| `ADMIN_EMAILS` | Not secret. Who may open the backoffice at `/admin`: comma-separated, case-insensitive. Empty means nobody. See "Backoffice" below. |
| `ADMIN_REQUIRE_GOOGLE` | Not secret, default `true`. Keep it `true` in production; see "Backoffice". |

Generate secrets with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"                       # JWT_SECRET
python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"  # TOKEN_ENCRYPTION_KEY
```

## TLS

Terminate TLS at a reverse proxy (Caddy, nginx, or your platform's load balancer) in
front of the web tier, and set `WEB_ORIGIN` to the `https://` origin. The session cookie
sets `Secure` automatically once `WEB_ORIGIN` is https.

## Backups

Back up the `api-data` volume. It holds the SQLite database and every generated image;
there is no other copy. A plain file copy is consistent enough for SQLite if the API is
stopped, or use `sqlite3 isramarket.db ".backup"` for an online copy.

## Weekly research job

The ongoing research (competitors, Google searches, the Israeli calendar, the business's
own results and site — see `api/app/services/research.py`) runs once a week per business.
There is no scheduler inside the API; call the job from cron on the host:

```bash
# Sundays 06:00 (host time). Skips any business researched in the last 6 days.
0 6 * * 0  cd /srv/isramarket && docker compose exec -T api python -m app.jobs.weekly_research >> /var/log/isramarket-research.log 2>&1
```

Locally: `cd api && .venv/bin/python -m app.jobs.weekly_research` (`--business-id 1`,
`--force`, `--dry-run`). Each run makes one strategy-model call per business, a few Google
autocomplete requests and one small homepage read per site. Scheduled runs do not use the
owner's 3 manual runs a day (`POST /research/run`). Exit code 1 means at least one business
failed; the others still ran.

## Cost note

Images go to Muse Image first ($0.01 each, new images and edits of the owner's own
photos), and to Nano Banana 2 (`gemini-3.1-flash-image` at 1K, about $0.068) only when
Muse definitively rejects the request (docs/design-dna.md, "Model routing"). Timeouts and
ambiguous results retain a spend reservation without automatic fallback. Each attempt and
its estimated cost is in the `image_usage` table. `REAL_PHOTO_FIRST=true` means a card
starts from the business's own photo that best matches the post, edited to its Design DNA.
`IMAGE_GENERATE_PROVIDER` / `IMAGE_EDIT_PROVIDER=gemini` skip Muse; set
`GEMINI_IMAGE_MODEL=gemini-3-pro-image` at `GEMINI_IMAGE_SIZE=1K` for that tier.
Customer image generation is restricted to allowlisted models at 1K. Account-level
successful-unit, attempt and spend caps apply before submission, independently of the
payment gate: see [media generation limits](docs/media-generation-limits.md).

Campaign video defaults to `CAMPAIGN_VIDEO_ENABLED=true` with `VIDEO_MODEL=muse-video-2.0`.
Set the switch to false to stop new renders. Each account shares two successful renders
or generative edits, four attempts and a $3 ceiling per paid period. A completed live
₪99 sale for the current subscription and plan is required, even with billing enforcement
off. Test sales and historical payments without live provenance do not unlock video.
Cancellation keeps paid access until the end of the paid period. Sandbox checkout,
trial, payment failure, exemptions alone and grace periods cannot start paid renders.

Muse uses 720p at $0.08 per input or output second, with a 15-second output limit.
Short requests outside Muse's duration range use the configured Google route.
The default fallback is `VIDEO_FALLBACK_MODEL=gemini-omni-1.2-flash`. A definitive
eligible refusal allows one separately reserved fallback. Timeouts retain their hold.

Nothing in the app generates an image while browsing — only an explicit click does.

## Backoffice

`/admin` lists every account (stage, last active, connections, billing, this month's AI
cost) and lets the owner make a one-time password link, sign an account out everywhere,
suspend or reactivate it, mark it free, or delete it. Every action is in the audit log
(the backoffice's second tab, `admin_audit` table). Code: `api/app/routers/admin.py`,
`api/app/services/admin_access.py`, `api/app/services/backoffice.py`; tests:
`api/tests/test_admin.py`.

**Who is an admin.** A signed-in, active account whose email is in `ADMIN_EMAILS` and,
with `ADMIN_REQUIRE_GOOGLE=true` (the default), that is linked to Google *and* whose
current session came from "להמשיך עם Google" (the session token carries how it was signed
in). A password session of the same account gets 403. This proves Google sign-in, not
that Google challenged for a second factor. Enable Google 2-Step Verification on every
allowlisted owner's Google account before enabling backoffice access; this is an
operational prerequisite, not a claim checked by IsraMarket's session token.
Keep it `true`: password signup does not verify the address,
so with `false` anyone who registers the owner's address with a password first is an
admin. Every `/admin` route checks this on the server (401 without a session, 403
otherwise, the same answer whatever the reason). The web app shows the link only in the
admin's own account menu (`/account`), and `/admin` and `/reset/...` are `noindex` with no
referrer.

**Setting it in production (the GCE VM).** These are non-secret tunables, so they go in
`/etc/isramarket/extra.env`, which `deploy/gcp/render-env.sh` appends to the container
environment as it is (no change to the script is needed):

```bash
gcloud compute ssh isramarket-vm --project isramarket --zone me-west1-a --tunnel-through-iap
sudo nano /etc/isramarket/extra.env        # add the two lines below
#   ADMIN_EMAILS=the-owner@gmail.com
#   ADMIN_REQUIRE_GOOGLE=true
sudo /srv/isramarket/deploy/gcp/update.sh --recreate
```

Then sign in on the site with "להמשיך עם Google" using that Google account (a password
sign-in is not enough), open `/account`, and follow "ניהול החשבונות". Sessions signed in
before this release carry no sign-in method and count as password sessions: sign in with
Google once more.

**Reset links.** "קישור לסיסמה חדשה" returns the link once (`/reset/<token>`, 32 random
bytes). Only its SHA-256 is stored, it works once, for 24 hours, a newer link revokes
older unused ones, and using it signs out every session of the account. The token is
never logged or written to the audit log; the reset page sends it in a POST body, never
a query string, and the attempts are rate-limited like sign-in. Send it to the person
yourself (e.g. WhatsApp); there is no email sending.

**Suspension** blocks password and Google sign-in and every authenticated call with 403
`account_suspended` (the web app shows a Hebrew notice with the contact address), signs
out every session, and keeps the data. The weekly research job and source analysis skip
suspended accounts. A suspended person cannot delete their own account; the owner can.

**Deletion** runs the same pipeline as "delete my account"
(`api/app/services/account_deletion.py`), confirmed by typing the account's email. The
audit entry survives the account (it holds ids and an action name only).

**Free accounts** (`users.billing_exempt`) are never locked by `BILLING_ENFORCE`, see no
payment reminder, and `/billing` says the account is open without payment.

**Usage and limits** live in the account detail in `/admin`. Sort by this month's
cost and open an account. The cost filter covers the current UTC calendar month
and the three preceding months. A campaign means the workspace's target month.
Expanding one shows direct post spend and work shared across the plan. A batch
that writes several posts stays shared. Earlier activity without a reliable
campaign link is listed separately. The view omits prompts and customer content.

The ₪99 plan stays unchanged. All workspaces of one owner share these limits
in `api/app/services/media_allowances.py`. Each cell lists completed provider
calls, maximum attempts and the USD spend ceiling, in that order.

| Period | Images | Generated video | Writing, analysis, vision and transcription |
| --- | --- | --- | --- |
| First trial | 20 / 40 / $2 | Disabled | 120 / 180 / $2 |
| Paid renewal period | 60 / 120 / $5 | 2 / 4 / $3 | 400 / 600 / $4 |

These are upper bounds. The limits do not activate disabled providers or features.
The first applicable limit stops the next paid request. Reservations include
the estimated maximum cost of the next call. Retries and fallbacks each need
a reservation. The trial does not replenish while an account is unpaid.
Local editing without a provider call uses none of these allowances. The
experimental Muse Spark text route has no tariff and cannot spend against
an account. Its configured fallback can use the metered text gateway.

Estimates use token receipts, billable seconds or model list prices. They
exclude hosting, ad spend, anonymous pre-signup requests and provider discounts.
A provider success still costs money if the local export fails. A missing
receipt can leave a pending hold. A conservative ceiling kept against a
budget is displayed separately from estimated spend. Verify an ambiguous
result with the provider before settling it through the internal settlement
function. Never release a hold solely because the job timed out.

Startup adds columns to the existing SQLite tables. Back up the database
before deploying. `media_attempts` records each reservation independently of
editor transactions. `model_usage` and `image_usage` rows linked through
`attempt_id` are excluded from historical sums to avoid counting them twice.
Deploy the API before the web client and restart background workers with it.

## Before you call it live

- [ ] `ENVIRONMENT=production` set (otherwise the default-secret guard is inactive).
- [ ] `JWT_SECRET` and `TOKEN_ENCRYPTION_KEY` set to real random values.
- [ ] `WEB_ORIGIN` is the real https origin.
- [ ] GA4/Meta apps configured with redirect URIs pointing at your real `API_ORIGIN`.
- [ ] `api-data` volume mounted and covered by backups.
- [ ] Only the web port published.
- [ ] `curl -fsS https://your-host/backend/health` returns `{"ok":true,...}`.
- [ ] `ADMIN_EMAILS` set, `ADMIN_REQUIRE_GOOGLE` left `true`, and `/admin` opens after a Google sign-in.
- [ ] Every allowlisted owner's Google account has 2-Step Verification enabled.

### Instagram Stories capture

`deploy/gcp/install-story-capture.sh` installs `isramarket-stories.timer` on the VM,
called by bootstrap/update. When deploying this addition with an older update script,
run the installer once after health succeeds. Verify the timer with
`systemctl list-timers isramarket-stories.timer` and use
`isramarket-compose exec -T api python -m app.jobs.capture_stories --dry-run`
to verify eligibility without contacting Meta.

Hourly captures use only the selected account's existing Facebook user grant and known
read scopes. Suspended/locked accounts and recent successful or failed reads are skipped;
one failure does not stop other customers. No AI calls, new permissions or publishing.
Counts captured while a Story is available survive expiry with their original read dates.
They are captured observations, not guaranteed final totals: Meta can withhold small
counts, reads can fail, and Stories deleted before a read cannot be recovered. The app
matches pasted Story links by media ID, never by caption. C3 Page insights and authenticated
`story_insights` webhooks are separate follow-ups; hourly polling uses the supported API.
Rollbacks to a version without this job must disable the timer.

## GPT text routing (12 October 2026)

Set these non-secret tunables in `/etc/isramarket/extra.env`:

```text
TEXT_PROVIDER=openai
TEXT_FALLBACK_PROVIDER=gemini
POST_MODEL=openai
OPENAI_STRATEGY_MODEL=gpt-6.1-sol
OPENAI_LITE_MODEL=gpt-6-luna
```

`openai-api-key` supplies `OPENAI_API_KEY` through `render-env.sh`. Provision the
secret and grant the VM service account secretAccessor on this secret only, following
`deploy/gcp/secrets.md`. A missing key refuses environment rendering/startup before
serving the selected GPT route. Use the regular exact-revision update and backup path.

Luna uses LOW reasoning for analytics, Hebrew interview questions, small rewrites and checks.
Non-Hebrew interviews use Sol LOW because Luna Low sometimes returned Hebrew questions
when Arabic/Russian was requested. A script check falls back to the existing localized
question if a provider reply is primarily in the wrong language; it never retries.
Sol uses the workload's LOW or MEDIUM setting for site extraction, research, strategy,
post writing, support and Design DNA. All calls use Standard Responses processing,
strict JSON output and `store=false`; no hosted tools or autonomous account actions.
Our existing guarded site/source readers provide research evidence. Site screenshots
and owner photos used for understanding can be sent as vision inputs. API abuse logs
and prompt caching still follow the provider's data policy, disclosed on `/security`.

Calls are capped at 4,096 output tokens for Luna or 16,384 for Sol unless the workload
has a smaller explicit cap. At most two attempts on transient HTTP failures; explicit
single-attempt callers stay single-attempt with GPT. No GPT retry of timeouts, billing,
authentication, refusal or incomplete output. Backoffice costs count visible output,
reasoning, cached input and cache writes once at the actual GPT model's rates.

With `TEXT_FALLBACK_PROVIDER=gemini`, GPT transport/timeouts, exhausted transient HTTP
errors and unavailable quota/billing/auth can trigger one Gemini call. Refusals, invalid
requests, malformed/incomplete output and programming errors do not switch providers.
The fallback uses the same prompt, schema, language instructions and vision inputs:
Luna tasks use the configured Gemini lite slot; Sol tasks use their original deeper
slot, or the strategy slot for explicit GPT posts. SDK and app retries are disabled
for that fallback call. GPT receives 65% of the configured timeout when fallback is
enabled; Gemini receives only the remaining request budget, and starts only with at
least one second remaining. Output caps carry across. A timed-out GPT request may still
be billed; returned usage is attributed to the actual provider/model. Set the fallback
to `none` to disable it. Startup refuses an enabled fallback without a Gemini key.

Media providers, allowances, existing saved plans/posts and connector grants are unchanged.
No database migration is required. `/backend/health` reports `text_provider` and
`text_ready`, `text_fallback_provider` and `text_fallback_ready` as configuration indicators,
not proof of provider availability. Verify one
fictional structured call inside the running API plus the affected customer journey.

Rollback: restore `TEXT_PROVIDER=gemini` **and** `POST_MODEL=gemini` in extra.env and
run `update.sh --recreate`. For code rollback, restore those tunables first, then deploy
the previous commit printed by update.sh. Existing media engines retain their keys.
