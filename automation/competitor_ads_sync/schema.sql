create table if not exists public.competitor_ads (
    id bigint generated always as identity primary key,
    ad_archive_id text unique not null,
    competitor text,
    page_name text,
    headline text,
    body text,
    cta_text text,
    link_url text,
    image_url text,
    video_url text,
    ad_snapshot_url text,
    start_date text,
    inserted_at timestamptz not null default now()
);

create index if not exists competitor_ads_competitor_idx
    on public.competitor_ads (competitor, inserted_at desc);

alter table public.competitor_ads enable row level security;
