-- Run once in the Supabase SQL editor for this project
-- (https://supabase.com/dashboard/project/gjfzdikgqxuxlnamicts/editor)

create table if not exists public.meta_leads (
    id bigint generated always as identity primary key,
    lead_id text unique not null,
    created_time timestamptz,
    first_name text,
    last_name text,
    full_name text,
    email text,
    phone text,
    is_us boolean default false,
    ad_id text,
    campaign_id text,
    platform text,
    form_id text,
    status text default 'meta_pulled',
    forwarded_at timestamptz,
    inserted_at timestamptz not null default now()
);

create index if not exists meta_leads_created_time_idx
    on public.meta_leads (created_time desc);

-- Row Level Security: keep this table service-role-only. The sync script
-- writes with the service role key, which bypasses RLS entirely, so leaving
-- RLS enabled with no public policies means anon/authenticated clients get
-- nothing back by default.
alter table public.meta_leads enable row level security;
