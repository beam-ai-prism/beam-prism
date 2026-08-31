#!/usr/bin/env python3
"""Pull live competitor ads from Meta's Ad Library (via Apify), track which
ones are new in Supabase, and hand new ads off to a Focal Workflow so they
land on the "Ad Reference" board automatically.

Why Apify instead of the official Meta Ad Library API: the official
ads_archive endpoint requires the calling app to complete Meta business
verification for Ad Library access, which is a multi-day approval process
and only returns limited creative metadata (no direct image/video asset,
just ad_snapshot_url which needs a logged-in browser to render). The Apify
actor scrapes the public Ad Library UI directly and returns the actual
creative (image/video URLs, headline, body, CTA) with no approval wait -
the same actor already used earlier in this workspace for ad research
(curious_coder/facebook-ads-library-scraper).

Required environment variables:
    APIFY_TOKEN                Apify API token
    SUPABASE_URL
    SUPABASE_SERVICE_ROLE_KEY

Optional:
    FOCAL_INGEST_WEBHOOK_URL   Custom-webhook trigger URL for a Focal Workflow
                               that ingests one ad into the Ad Reference board
                               (see ../README.md for the workflow spec)
    FOCAL_INGEST_WEBHOOK_TOKEN Token for that webhook, if Focal requires one
    COMPETITORS_FILE           Defaults to competitors.json next to this script
    APIFY_ACTOR_ID             Defaults to curious_coder~facebook-ads-library-scraper
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

DEFAULT_ACTOR_ID = "curious_coder~facebook-ads-library-scraper"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def env(name, default=None, required=False):
    value = os.environ.get(name, default)
    if required and not value:
        print(f"Missing required environment variable: {name}", file=sys.stderr)
        sys.exit(1)
    return value


def http_request(method, url, headers=None, body=None, timeout=60):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as err:
        body_text = err.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {err.code} for {url}: {body_text}") from err


def load_competitors():
    path = env("COMPETITORS_FILE", os.path.join(SCRIPT_DIR, "competitors.json"))
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def run_apify_actor(token, actor_id, run_input, poll_seconds=5, timeout_seconds=600):
    slug = actor_id.replace("/", "~")
    start_url = f"https://api.apify.com/v2/acts/{slug}/runs?token={token}"
    _, run = http_request("POST", start_url, headers={"Content-Type": "application/json"}, body=run_input)
    run_id = run["data"]["id"]

    status_url = f"https://api.apify.com/v2/actor-runs/{run_id}?token={token}"
    waited = 0
    while waited < timeout_seconds:
        _, status_payload = http_request("GET", status_url)
        status = status_payload["data"]["status"]
        if status in ("SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"):
            if status != "SUCCEEDED":
                raise RuntimeError(f"Apify run {run_id} ended with status {status}")
            dataset_id = status_payload["data"]["defaultDatasetId"]
            items_url = f"https://api.apify.com/v2/datasets/{dataset_id}/items?token={token}&clean=true"
            _, items = http_request("GET", items_url)
            return items or []
        time.sleep(poll_seconds)
        waited += poll_seconds
    raise RuntimeError(f"Apify run {run_id} did not finish within {timeout_seconds}s")


def normalize_ad(competitor_name, item):
    return {
        "ad_archive_id": str(item.get("adArchiveID") or item.get("ad_archive_id") or item.get("id") or ""),
        "competitor": competitor_name,
        "page_name": item.get("pageName") or item.get("page_name") or "",
        "headline": item.get("title") or item.get("headline") or "",
        "body": item.get("body") or item.get("adText") or "",
        "cta_text": item.get("ctaText") or item.get("cta_text") or "",
        "link_url": item.get("linkUrl") or item.get("link_url") or "",
        "image_url": item.get("imageUrl") or item.get("originalImageUrl") or "",
        "video_url": item.get("videoUrl") or "",
        "ad_snapshot_url": item.get("adSnapshotUrl") or item.get("snapshot_url") or "",
        "start_date": str(item.get("startDate") or item.get("start_date") or ""),
    }


def get_existing_ad_ids(supabase_url, service_key, ad_archive_ids):
    if not ad_archive_ids:
        return set()
    ids_csv = ",".join(f'"{i}"' for i in ad_archive_ids)
    url = f"{supabase_url.rstrip('/')}/rest/v1/competitor_ads?select=ad_archive_id&ad_archive_id=in.({ids_csv})"
    headers = {"apikey": service_key, "Authorization": f"Bearer {service_key}"}
    _, rows = http_request("GET", url, headers=headers)
    return {row["ad_archive_id"] for row in (rows or [])}


def insert_ads(supabase_url, service_key, ads):
    if not ads:
        return []
    url = f"{supabase_url.rstrip('/')}/rest/v1/competitor_ads?on_conflict=ad_archive_id"
    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=ignore-duplicates,return=representation",
    }
    _, inserted = http_request("POST", url, headers=headers, body=ads)
    return inserted or []


def push_to_focal(webhook_url, webhook_token, ad):
    headers = {"Content-Type": "application/json"}
    if webhook_token:
        headers["Authorization"] = f"Bearer {webhook_token}"
    http_request("POST", webhook_url, headers=headers, body=ad)


def main():
    apify_token = env("APIFY_TOKEN", required=True)
    supabase_url = env("SUPABASE_URL", required=True)
    service_key = env("SUPABASE_SERVICE_ROLE_KEY", required=True)
    actor_id = env("APIFY_ACTOR_ID", DEFAULT_ACTOR_ID)
    focal_webhook = env("FOCAL_INGEST_WEBHOOK_URL")
    focal_webhook_token = env("FOCAL_INGEST_WEBHOOK_TOKEN")

    competitors = load_competitors()
    total_new = 0

    for competitor in competitors:
        name = competitor.get("name", "unknown")
        run_input = {"count": 40}
        if competitor.get("facebook_page_id"):
            run_input["pageIDs"] = [competitor["facebook_page_id"]]
        elif competitor.get("search_terms"):
            run_input["searchTerms"] = competitor["search_terms"]
        else:
            print(f"Skipping {name}: no facebook_page_id or search_terms configured", file=sys.stderr)
            continue

        print(f"Fetching ads for {name}...")
        items = run_apify_actor(apify_token, actor_id, run_input)
        ads = [normalize_ad(name, item) for item in items]
        ads = [ad for ad in ads if ad["ad_archive_id"]]

        existing_ids = get_existing_ad_ids(supabase_url, service_key, [a["ad_archive_id"] for a in ads])
        new_ads = [ad for ad in ads if ad["ad_archive_id"] not in existing_ids]

        inserted = insert_ads(supabase_url, service_key, new_ads)
        print(f"{name}: {len(items)} ad(s) scraped, {len(inserted)} new")
        total_new += len(inserted)

        if focal_webhook:
            for ad in inserted:
                try:
                    push_to_focal(focal_webhook, focal_webhook_token, ad)
                except Exception as exc:  # noqa: BLE001 - log and keep going
                    print(f"Failed to push ad {ad.get('ad_archive_id')} to Focal: {exc}", file=sys.stderr)

    print(f"Done. {total_new} new competitor ad(s) this run.")


if __name__ == "__main__":
    main()
