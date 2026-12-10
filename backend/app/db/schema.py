"""Platform table names (Supabase Postgres)."""

from __future__ import annotations

from app.core.config import settings

# Legacy alias used by the old MySQL bootstrap script.
DATABASE = settings.MYSQL_DATABASE


class Tables:
    users = "users"
    payments = "payments"
    password_tokens = "password_setup_tokens"
    contact_leads = "contact_leads"
    support_tickets = "support_tickets"
    opportunity_details = "opportunity_details"
    company_hiring_signals = "company_hiring_signals"
    outreach_messages = "outreach_messages"
    opportunity_activities = "opportunity_activities"
    opportunity_assignments = "opportunity_assignments"
    naics_codes = "naics_codes"
    user_naics_codes = "user_naics_codes"
    radar_runs = settings.TABLE_RADAR_RUNS
    radar_jobs = settings.TABLE_RADAR_JOBS
    radar_vendors = settings.TABLE_RADAR_VENDORS
    app_notifications = "app_notifications"
    curated_opportunities = "curated_opportunities"
    curated_opportunity_visibility = "curated_opportunity_visibility"
    workspace_smtp_settings = "workspace_smtp_settings"
    companies = "companies"
    opportunity_crm_states = "opportunity_crm_states"
    saved_views = "saved_views"
    sdr_companies = "sdr_companies"
    sdr_contacts = "sdr_contacts"
    sdr_campaigns = "sdr_campaigns"
    sdr_outreach_queue = "sdr_outreach_queue"
    sdr_suppression_list = "sdr_suppression_list"
