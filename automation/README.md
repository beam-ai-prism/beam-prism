# Automation

Scheduled GitHub Actions jobs that sync external data into Supabase (and, for
competitor ads, back into Focal). Each subfolder is self-contained with its
own README, Supabase schema, and required secrets.

- [`meta_lead_sync/`](./meta_lead_sync/) - Meta lead-ad leads -> Supabase, replacing the polling half of the Focal "Prism Meta Lead Poller" flow. Daily cron for now; tighten once verified.
- [`competitor_ads_sync/`](./competitor_ads_sync/) - Meta Ad Library (via Apify) -> Supabase -> a Focal Workflow that lands new competitor ads on the Ad Reference board.

Both scripts are dependency-free Python (stdlib `urllib` only) so the
workflows need no `pip install` step beyond what's already on the
`ubuntu-latest` runner.
