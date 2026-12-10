-- 20261210_12_crm_notes_followups_saved_views.sql
-- Persist per-opportunity CRM notes/follow-up dates and workspace saved views.

create table if not exists public.opportunity_crm_states (
  id              bigserial primary key,
  user_id         bigint not null references public.users (id) on delete cascade,
  opportunity_id  text not null,
  notes           text,
  follow_up_at    timestamptz,
  updated_by      bigint references public.users (id) on delete set null,
  updated_at      timestamptz not null default now(),
  constraint uq_opportunity_crm_states_user_opp unique (user_id, opportunity_id)
);

create index if not exists ix_opportunity_crm_states_user_followup
  on public.opportunity_crm_states (user_id, follow_up_at)
  where follow_up_at is not null;

drop trigger if exists trg_opportunity_crm_states_updated_at on public.opportunity_crm_states;
create trigger trg_opportunity_crm_states_updated_at
  before update on public.opportunity_crm_states
  for each row execute function public.set_updated_at();

alter table public.opportunity_crm_states enable row level security;

create table if not exists public.saved_views (
  id          bigserial primary key,
  user_id     bigint not null references public.users (id) on delete cascade,
  created_by  bigint references public.users (id) on delete set null,
  name        text not null,
  scope       text not null default 'opportunities',
  filters     jsonb not null default '{}'::jsonb,
  created_at  timestamptz not null default now()
);

create index if not exists ix_saved_views_user_created
  on public.saved_views (user_id, created_at desc);

alter table public.saved_views enable row level security;
