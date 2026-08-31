#!/usr/bin/env python3
"""Pull new Meta lead-ad leads and upsert them into Supabase.

Replaces the polling half of the Focal "Prism Meta Lead Poller" flow with a
version that runs on a schedule outside Focal and writes to Supabase instead
of (or in addition to) Focal's internal datastore.

Required environment variables:
    META_ACCESS_TOKEN         Meta Graph API access token (page/system-user token
                               with leads_retrieval permission on the form's page)
    SUPABASE_URL              e.g. https://gjfzdikgqxuxlnamicts.supabase.co
    SUPABASE_SERVICE_ROLE_KEY Service-role key (bypasses RLS; keep server-side only)

Optional:
    META_FORM_ID              Defaults to the Prism lead form used by the Focal flow
    META_API_VERSION          Defaults to v23.0
    META_LEADS_LIMIT          Page size per Graph API request, default 100
    FORWARD_WEBHOOK_URL       If set, newly-inserted US leads are POSTed here
    FORWARD_WEBHOOK_TOKEN     Bearer token for FORWARD_WEBHOOK_URL
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

DEFAULT_FORM_ID = "1389604819975494"
DEFAULT_API_VERSION = "v23.0"
TITLES = {
    "dr", "mr", "mrs", "ms", "miss", "mx", "prof", "professor", "rev",
    "reverend", "sir", "madam", "fr", "pastor", "capt", "sgt", "lt", "col",
    "gen", "hon", "eng", "engr",
}


def env(name, default=None, required=False):
    value = os.environ.get(name, default)
    if required and not value:
        print(f"Missing required environment variable: {name}", file=sys.stderr)
        sys.exit(1)
    return value


def http_request(method, url, headers=None, body=None, retries=2, timeout=20):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    last_err = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as err:
            body_text = err.read().decode("utf-8", "replace")
            last_err = RuntimeError(f"HTTP {err.code} for {url}: {body_text}")
            if err.code < 500 or attempt == retries:
                raise last_err
        except urllib.error.URLError as err:
            last_err = err
            if attempt == retries:
                raise
        time.sleep(2 ** attempt)
    raise last_err


def norm_token(tok):
    return tok.lower().strip(".,'\"")


def parse_lead(item):
    fields = {}
    for fd in item.get("field_data") or []:
        key = str(fd.get("name") or "").strip().lower()
        values = fd.get("values") or []
        fields[key] = str(values[0]) if values else ""

    full = fields.get("full_name", "").strip()
    if not full:
        full = (fields.get("first_name", "") + " " + fields.get("last_name", "")).strip()

    parts = full.split()
    while len(parts) > 1 and norm_token(parts[0]) in TITLES:
        parts.pop(0)
    full = " ".join(parts)
    first = parts[0] if parts else ""
    last = " ".join(parts[1:]) if len(parts) > 1 else ""

    phone_raw = fields.get("phone_number", "").strip()
    digits = "".join(c for c in phone_raw if c.isdigit())
    if not digits:
        e164 = ""
    elif len(digits) == 10:
        e164 = "+1" + digits
    else:
        e164 = "+" + digits

    return {
        "lead_id": str(item.get("id") or ""),
        "created_time": str(item.get("created_time") or ""),
        "first_name": first,
        "last_name": last,
        "full_name": full,
        "email": fields.get("email", "").strip(),
        "phone": e164,
        "is_us": e164.startswith("+1"),
        "ad_id": str(item.get("ad_id") or ""),
        "campaign_id": str(item.get("campaign_id") or ""),
        "platform": str(item.get("platform") or ""),
        "form_id": DEFAULT_FORM_ID,
        "status": "meta_pulled",
    }


def fetch_leads(access_token, form_id, api_version, limit):
    url = (
        f"https://graph.facebook.com/{api_version}/{form_id}/leads"
        f"?fields=id,created_time,field_data,ad_id,campaign_id,platform&limit={limit}"
    )
    headers = {"Authorization": f"Bearer {access_token}"}
    leads = []
    pages_fetched = 0
    max_pages = 20  # hard safety cap
    while url and pages_fetched < max_pages:
        _, payload = http_request("GET", url, headers=headers)
        payload = payload or {}
        for item in payload.get("data", []):
            leads.append(parse_lead(item))
        url = (payload.get("paging") or {}).get("next")
        pages_fetched += 1
    return leads


def upsert_leads(supabase_url, service_key, leads):
    """Insert leads that do not already exist (by lead_id). Returns the rows
    Supabase actually inserted, i.e. the genuinely new leads for this run."""
    if not leads:
        return []
    url = f"{supabase_url.rstrip('/')}/rest/v1/meta_leads?on_conflict=lead_id"
    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=ignore-duplicates,return=representation",
    }
    _, inserted = http_request("POST", url, headers=headers, body=leads)
    return inserted or []


def forward_lead(webhook_url, webhook_token, lead):
    headers = {"Content-Type": "application/json"}
    if webhook_token:
        headers["Authorization"] = f"Bearer {webhook_token}"
    body = {
        "record_type": "lead",
        "source": "meta",
        "platform": "meta",
        "lead_id": lead["lead_id"],
        "created_time": lead["created_time"],
        "first_name": lead["first_name"],
        "last_name": lead["last_name"],
        "full_name": lead["full_name"],
        "email": lead["email"],
        "phone_number": lead["phone"],
        "form_id": lead["form_id"],
    }
    http_request("POST", webhook_url, headers=headers, body=body, retries=1)


def main():
    access_token = env("META_ACCESS_TOKEN", required=True)
    supabase_url = env("SUPABASE_URL", required=True)
    service_key = env("SUPABASE_SERVICE_ROLE_KEY", required=True)
    form_id = env("META_FORM_ID", DEFAULT_FORM_ID)
    api_version = env("META_API_VERSION", DEFAULT_API_VERSION)
    limit = env("META_LEADS_LIMIT", "100")
    webhook_url = env("FORWARD_WEBHOOK_URL")
    webhook_token = env("FORWARD_WEBHOOK_TOKEN")

    leads = fetch_leads(access_token, form_id, api_version, limit)
    print(f"Fetched {len(leads)} lead(s) from Meta form {form_id}")

    new_rows = upsert_leads(supabase_url, service_key, leads)
    print(f"Inserted {len(new_rows)} new lead(s) into Supabase (rest already existed)")

    if webhook_url:
        forwarded = 0
        for row in new_rows:
            if row.get("is_us"):
                try:
                    forward_lead(webhook_url, webhook_token, row)
                    forwarded += 1
                except Exception as exc:  # noqa: BLE001 - log and keep going
                    print(f"Failed to forward lead {row.get('lead_id')}: {exc}", file=sys.stderr)
        print(f"Forwarded {forwarded} new US lead(s) to {webhook_url}")
    else:
        print("FORWARD_WEBHOOK_URL not set, skipping forward step")


if __name__ == "__main__":
    main()
