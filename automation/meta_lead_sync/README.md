# Meta lead sync (Meta -> Supabase, via GitHub Actions)

Replaces the polling half of the Focal "Prism Meta Lead Poller" flow. Instead
of Focal polling every 5 minutes and writing to its own datastore, a GitHub
Actions job runs on a cron schedule, pulls new leads from the Meta lead-ad
form via the Graph API, and upserts them into Supabase. New US leads are
still forwarded to the existing call-agent webhook so nothing downstream
changes.

## One-time setup

1. **Rotate credentials.** The Meta access token and the
   `semantiq.hook.nmbs.me` bearer token that were previously embedded in the
   Focal flow export are considered exposed (they were in a plaintext JSON
   file). Generate a new long-lived Meta token (a System User token is more
   durable than a short-lived user token) and rotate the webhook's bearer
   token before wiring this up.

2. **Create the Supabase table.** Run [`schema.sql`](./schema.sql) once in
   the SQL editor for this project:
   https://supabase.com/dashboard/project/gjfzdikgqxuxlnamicts/editor

3. **Add GitHub Actions secrets** (repo Settings -> Secrets and variables ->
   Actions):

   | Secret | Value |
   | --- | --- |
   | `META_ACCESS_TOKEN` | New long-lived/system-user Graph API token with `leads_retrieval` on the form's page |
   | `META_FORM_ID` | `1389604819975494` (or leave unset to use this default) |
   | `SUPABASE_URL` | `https://gjfzdikgqxuxlnamicts.supabase.co` |
   | `SUPABASE_SERVICE_ROLE_KEY` | Service role key from Supabase project settings -> API |
   | `FORWARD_WEBHOOK_URL` | The rotated `semantiq.hook.nmbs.me/semantiq-prism-lead` URL (omit to disable forwarding) |
   | `FORWARD_WEBHOOK_TOKEN` | The rotated bearer token for that webhook |

4. Trigger the workflow manually once (Actions tab -> "Meta Lead Sync" ->
   "Run workflow") to confirm it inserts rows into `meta_leads` before
   trusting the schedule.

## How it works

- `sync_leads.py` GETs `graph.facebook.com/<version>/<form_id>/leads`,
  paginating through `paging.next` (capped at 20 pages per run as a safety
  limit).
- Each lead is parsed the same way the Focal flow's "Parse Leads" node did:
  honorifics stripped from `full_name`, phone normalized to E.164, and a
  `is_us` flag set for `+1` numbers.
- Leads are upserted into `meta_leads` with `Prefer:
  resolution=ignore-duplicates` on `lead_id` as the conflict key, so re-runs
  are idempotent - Supabase only returns the rows that were genuinely new
  this run.
- New rows where `is_us` is true are POSTed to `FORWARD_WEBHOOK_URL` in the
  same shape the old "Forward To Hook" node used, so the Prism Leads call
  agent keeps dialing them.

## Cadence

The workflow ships with a **daily** cron per the initial ask. Once verified,
tighten `cron` in
[`../.github/workflows/meta-lead-sync.yml`](../../.github/workflows/meta-lead-sync.yml)
to hourly (`0 * * * *`) or shorter - a lead sitting in the queue for a full
day before the call agent even sees it will cost you response-time-sensitive
conversions. GitHub Actions' schedule minimum is roughly every 5 minutes in
practice, so you can go as tight as the old Focal poller if needed.

## Why this instead of staying inside Focal

- **Ownership and review**: the sync logic lives in git, gets PR review, and
  has a visible diff history - not a drag-and-drop flow only editable in
  Focal's UI.
- **Supabase as source of truth**: leads land in a real Postgres table you
  can join against other data (deals, product usage, etc.), instead of being
  locked inside Focal's internal datastore.
- **No vendor lock for core data infra**: Focal is a great fit for
  marketing/creative workflows (see the sibling `competitor_ads_sync/`
  automation, which intentionally *does* write back into Focal). Lead
  ingestion into your CRM/database is core product infrastructure and is
  better owned outside a marketing tool's automation layer.
