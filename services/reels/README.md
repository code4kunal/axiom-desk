# reels — Instagram Reels from the desk

Slides (journal screenshots/charts + text) → 1080×1920 MP4 → Instagram Graph API publish.
Publish is **dry-run by default**; a real post needs `--live` and env `IG_USER_ID` + `IG_ACCESS_TOKEN`.

```bash
uv sync --all-packages
uv run axiom-reels render services/reels/sample.json services/reels/out/sample.mp4
uv run axiom-reels publish --spec services/reels/sample.json --video-url https://<public-host>/sample.mp4
uv run pytest services/reels -q
```

Registry (agent + screen + command bar, via `services/api` `build_services`):
- `reels_plan` (READ): validates a spec, returns caption + the exact Graph API calls. Sends nothing.
- `reels_render` (WRITE_DRAFT): renders the MP4 to `REELS_OUT_DIR` (default `$TMPDIR/axiom-reels`).
- Image slides only when `REELS_MEDIA_DIR` is set, and only for files inside it (else 403).
- **No live-post capability**: posting is a person's act, CLI only (`axiom-reels publish --live`).

Spec JSON: `seconds_per_slide`, `caption`, `hashtags[]`, `slides[]` of `{title?, image?, text?}` (image paths relative to the spec).

## What Meta allows (read 2026-11-28 from developers.facebook.com, page "Updated: Oct 20, 2026")

| Fact | Source |
|---|---|
| Only **professional** (Business or Creator) accounts. Personal accounts: no API publishing. | instagram-platform/overview |
| **Instagram API with Instagram Login** serves pro accounts **without a Facebook Page**; host `graph.instagram.com`. FB-Login variant needs a linked Page, host `graph.facebook.com`. | overview, content-publishing |
| Own/managed account only → **Standard Access is enough; no App Review**. Advanced Access (App Review) only to serve accounts you don't own. | overview |
| Own account → no login flow needed; configure business login in App Dashboard, get IG app id/secret + long-lived token. | overview |
| Permissions (IG Login): `instagram_business_basic`, `instagram_business_content_publish`. | content-publishing |
| Flow: `POST /{ig-id}/media` (`media_type=REELS`, `video_url`, `caption`, `share_to_feed`) → `GET /{container}?fields=status_code` → `POST /{ig-id}/media_publish` (`creation_id`). | content-publishing, ig-user/media |
| Status values: `EXPIRED` (not published within 24h), `ERROR`, `FINISHED`, `IN_PROGRESS`, `PUBLISHED`. Poll once/min, max 5 min. | content-publishing |
| **Video must be on a public URL** — Meta cURLs it. Resumable upload (`rupload.facebook.com`) is **only for Facebook Login for Business** apps. | content-publishing |
| Reels spec: MP4/MOV, moov atom first, H.264/HEVC, closed GOP, 4:2:0, 23–60 fps, ≤1920 px wide, 9:16 recommended, VBR ≤25 Mbps, AAC ≤48 kHz, 128 kbps audio, 3 s–15 min, ≤300 MB. | ig-user/media |
| Rate limit: **docs disagree** — 100/24h (content-publishing page) vs 50/24h (media_publish + content_publishing_limit pages). Code reads live `config.quota_total`, falls back to 50. | three pages |
| Long-lived IG token: refresh via `GET graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token` when ≥24h old and unexpired; refreshed token valid 60 days. | reference/refresh_access_token |
| Examples use version `v27.0`. | content-publishing |

UNVERIFIED (not on the pages read): 2,200-char caption limit / 30-hashtag limit (enforced conservatively in code for caption length only); any restriction on brand-new accounts (none stated — Meta may still apply integrity/spam limits to fresh accounts, unknown); whether audio track is mandatory (we always add a silent AAC track).

Not done, by design: account creation, CAPTCHA, unofficial/private APIs, scraping.

## One-time manual setup (you, not the agent)

Dashboard menu names in steps 3–4 are from memory: **UNVERIFIED**, follow the dashboard's own wording.

1. **Create the Instagram account** in the app. Settings → Account type → **Switch to professional** (Creator or Business). Turn on 2FA.
2. **Meta developer account** at developers.facebook.com (log in with a Facebook account; verify phone/email).
3. **Create a Meta app** → use case *Manage messaging & content on Instagram* (Instagram API with Instagram Login). No Facebook Page needed.
4. App Dashboard → Instagram → *API setup with Instagram business login*: add the new IG account under **Instagram testers / Generate access tokens**, accept the tester invite in the Instagram app (Settings → Apps and websites), then **Generate token** with `instagram_business_basic` + `instagram_business_content_publish`. This yields a long-lived (60-day) token and the IG user id.
5. Put them in your shell/secret store yourself — never in the repo:
   `IG_USER_ID=...` and `IG_ACCESS_TOKEN=...` (the agent never reads them; it only checks they're set).
6. **Public video hosting**: Meta must fetch the MP4 over https. Pick one (e.g. S3/R2 public-read or presigned URL, Cloudflare R2 public bucket). Upload step is not automated here.
7. Calendar a token refresh every ~50 days (`refresh_access_token`, above). Not automated.

## Live post (only after an explicit yes)

```bash
uv run axiom-reels publish --spec <spec.json> --video-url https://<public-host>/<file>.mp4 --live
```

Checks quota → creates container → polls `status_code` (60 s × 5) → publishes only on `FINISHED`.
Token travels only in the `Authorization: Bearer` header; error bodies are truncated to 500 chars.
