-- 20261210_13_ai_sdr_phase1.sql
-- Admin-only AI SDR customer acquisition engine tables (Phase 1).

create table if not exists public.sdr_companies (
  id             bigserial primary key,
  name           text not null,
  domain         text not null unique,
  website_url    text not null,
  country        text not null default 'OTHER'
                   check (country in ('US', 'UK', 'IN', 'OTHER')),
  city           text,
  niche          text not null default 'general'
                   check (niche in ('it_tech', 'healthcare', 'finance', 'engineering', 'federal', 'general')),
  size_band      text,
  summary        text,
  hiring_focus   text,
  fit_score      integer not null default 0,
  icp_tier       text not null default 'tier_2'
                   check (icp_tier in ('tier_1', 'tier_2', 'skip')),
  source_type    text not null default 'manual_import',
  status         text not null default 'discovered'
                   check (status in ('discovered', 'researched', 'queued', 'contacted', 'replied', 'converted', 'suppressed')),
  researched_at  timestamptz,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);

create unique index if not exists uq_sdr_companies_domain_lower
  on public.sdr_companies (lower(domain));

create index if not exists ix_sdr_companies_status_tier_score
  on public.sdr_companies (status, icp_tier, fit_score desc, id desc);

create index if not exists ix_sdr_companies_country_niche
  on public.sdr_companies (country, niche);

drop trigger if exists trg_sdr_companies_updated_at on public.sdr_companies;
create trigger trg_sdr_companies_updated_at
  before update on public.sdr_companies
  for each row execute function public.set_updated_at();

alter table public.sdr_companies enable row level security;

create table if not exists public.sdr_contacts (
  id                bigserial primary key,
  company_id        bigint not null references public.sdr_companies (id) on delete cascade,
  full_name         text not null,
  title             text,
  email             text,
  email_confidence  text not null default 'unknown'
                      check (email_confidence in ('verified_public', 'pattern_inferred', 'unknown')),
  linkedin_url      text,
  is_primary        boolean not null default false,
  created_at        timestamptz not null default now()
);

create unique index if not exists uq_sdr_contacts_company_email
  on public.sdr_contacts (company_id, lower(email))
  where email is not null;

create index if not exists ix_sdr_contacts_company_primary
  on public.sdr_contacts (company_id, is_primary desc, id asc);

alter table public.sdr_contacts enable row level security;

create table if not exists public.sdr_campaigns (
  id                bigserial primary key,
  name              text not null,
  target_region     text not null default 'ALL',
  target_niche      text not null default 'ALL',
  value_prop_angle  text not null default 'live_hiring_signals',
  daily_send_limit  integer not null default 25,
  status            text not null default 'active'
                      check (status in ('draft', 'active', 'paused')),
  created_by        bigint references public.users (id) on delete set null,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);

drop trigger if exists trg_sdr_campaigns_updated_at on public.sdr_campaigns;
create trigger trg_sdr_campaigns_updated_at
  before update on public.sdr_campaigns
  for each row execute function public.set_updated_at();

alter table public.sdr_campaigns enable row level security;

create table if not exists public.sdr_outreach_queue (
  id               bigserial primary key,
  campaign_id      bigint references public.sdr_campaigns (id) on delete set null,
  company_id       bigint not null references public.sdr_companies (id) on delete cascade,
  contact_id       bigint references public.sdr_contacts (id) on delete set null,
  recipient_email  text not null,
  recipient_name   text,
  step_number      integer not null default 1 check (step_number >= 1),
  subject          text not null,
  body             text not null,
  approval_status  text not null default 'pending_review'
                     check (approval_status in ('pending_review', 'approved', 'rejected', 'sent', 'failed')),
  reviewed_by      bigint references public.users (id) on delete set null,
  reviewed_at      timestamptz,
  sent_at          timestamptz,
  error_message    text,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);

create index if not exists ix_sdr_outreach_queue_status_created
  on public.sdr_outreach_queue (approval_status, created_at desc, id desc);

create index if not exists ix_sdr_outreach_queue_company_step
  on public.sdr_outreach_queue (company_id, step_number);

create index if not exists ix_sdr_outreach_queue_sent_at
  on public.sdr_outreach_queue (sent_at)
  where sent_at is not null;

drop trigger if exists trg_sdr_outreach_queue_updated_at on public.sdr_outreach_queue;
create trigger trg_sdr_outreach_queue_updated_at
  before update on public.sdr_outreach_queue
  for each row execute function public.set_updated_at();

alter table public.sdr_outreach_queue enable row level security;

create table if not exists public.sdr_suppression_list (
  id          bigserial primary key,
  email       text,
  domain      text,
  reason      text not null default 'manual_block'
                check (reason in ('unsubscribed', 'bounced', 'existing_customer', 'manual_block')),
  created_by  bigint references public.users (id) on delete set null,
  created_at  timestamptz not null default now()
);

create unique index if not exists uq_sdr_suppression_email
  on public.sdr_suppression_list (lower(email))
  where email is not null;

create unique index if not exists uq_sdr_suppression_domain
  on public.sdr_suppression_list (lower(domain))
  where domain is not null;

alter table public.sdr_suppression_list enable row level security;
