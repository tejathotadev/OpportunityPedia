-- 20261123_11_performance_indexes.sql
-- Performance indexes to eliminate sequential scans and speed up searches and rollups

-- 1. Multi-column index on radar_jobs for fast user + provider + heat queries
create index if not exists ix_radar_jobs_user_provider_heat
  on public.radar_jobs (user_id, provider, heat);

-- 2. Index for sorting by posted_at
create index if not exists ix_radar_jobs_user_posted_at
  on public.radar_jobs (user_id, posted_at desc nulls last);

-- 3. Composite index on opportunity_details
create index if not exists ix_opportunity_details_user_notice_id
  on public.opportunity_details (user_id, notice_id);

-- 4. Index on company_hiring_signals for instant rollups
create index if not exists ix_company_hiring_signals_user_openings
  on public.company_hiring_signals (user_id, total_openings desc, company_name asc);

-- 5. pg_trgm extension for fast ILIKE searches on job titles and company names
create extension if not exists pg_trgm;

create index if not exists ix_radar_jobs_title_trgm
  on public.radar_jobs using gin (title gin_trgm_ops);

create index if not exists ix_radar_jobs_board_name_trgm
  on public.radar_jobs using gin (board_name gin_trgm_ops);
