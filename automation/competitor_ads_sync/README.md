# Competitor ads sync (Meta Ad Library -> Supabase -> Focal)

Answers "anything useful with Focal Workflows + API triggers, like pulling
new ads from Meta and our competitors?" — yes, and this is designed to slot
directly into the Focal Workflows product from
https://focal.inc/changelog/workflows rather than compete with it.

## Split of responsibility

| Step | Where it runs | Why |
| --- | --- | --- |
| Scrape competitor ads from Meta's Ad Library | GitHub Actions (this script, via Apify) | Needs a real scraper + Supabase dedupe state; not something Focal's node set does natively |
| Track "have we seen this ad before" | Supabase (`competitor_ads` table) | Durable, queryable dedupe state, shared with the lead-sync pipeline's infra |
| Land new ads on the "Ad Reference" board | **Focal Workflow**, triggered by webhook | Focal already owns that board; writing to it from Focal-native nodes (`create_media_from_url`, `create_board_row`) is simpler and more reliable than reverse-engineering Focal's write API from outside |

This mirrors the pattern in the Prism Meta Lead Poller export you shared:
that flow used a `custom-webhook` EventNode as its manual/external trigger.
The same mechanism is the "API trigger" the changelog refers to - any
external system (this GitHub Action) can POST to a Focal Workflow's webhook
URL to kick it off with a payload.

## Why Apify, not the official Meta Ad Library API

The official `ads_archive` Graph API endpoint needs your app to pass Meta's
Ad Library business verification (a manual review that can take days) and
even then mostly returns text metadata plus an `ad_snapshot_url` that
requires a logged-in browser to actually render the creative. The Apify
actor (`curious_coder/facebook-ads-library-scraper`, already used earlier in
this workspace for ad research) scrapes the public-facing Ad Library UI and
returns the actual image/video URLs directly - no approval wait, and it is
the source we already trust for creative research.

## One-time setup

1. Fill in real competitors in [`competitors.json`](./competitors.json) -
   either a `facebook_page_id` (recommended, stable) or `search_terms`.
2. Run [`schema.sql`](./schema.sql) once in the Supabase SQL editor.
3. **Build the Focal-side ingestion workflow** (in Focal's Workflows UI, not
   from this repo - Focal Workflows are authored inside Focal itself, the
   same way the Meta Lead Poller flow you shared was built):
   - `custom-webhook` EventNode as the trigger, accepting the ad fields this
     script POSTs (`ad_archive_id`, `competitor`, `page_name`, `headline`,
     `body`, `image_url`, `video_url`, `ad_snapshot_url`, `link_url`).
   - `create_media_from_url` action node using `image_url` (or `video_url`
     when present).
   - `create_board_row` action node into the Ad Reference board, in the
     column you already use for ad references, setting the competitor name,
     headline, and body as row fields alongside the created media.
   - Copy that workflow's webhook URL + token into this repo's
     `FOCAL_INGEST_WEBHOOK_URL` / `FOCAL_INGEST_WEBHOOK_TOKEN` GitHub
     secrets.
4. Add GitHub Actions secrets: `APIFY_TOKEN`, `SUPABASE_URL`,
   `SUPABASE_SERVICE_ROLE_KEY`, and the two Focal webhook secrets above.
5. Run the workflow manually once (`Actions` tab -> "Competitor Ads Sync" ->
   "Run workflow") and confirm rows land in `competitor_ads` and (if wired
   up) new cards appear on the Ad Reference board.

## Extending this later

- Same pattern works for "new Prism ads from our own account" - point a
  second competitors.json-style config at your own page ID instead of a
  competitor's, so freshly-launched creative auto-lands in a Focal board for
  review the same day it goes live.
- If you want change-detection on an ad's own performance (not just "is it
  new"), that's a Meta Marketing API (`insights` edge) job, not Ad Library -
  a separate, smaller script since it needs your own ad account access
  token rather than the public Ad Library.
