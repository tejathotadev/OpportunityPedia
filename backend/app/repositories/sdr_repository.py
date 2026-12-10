"""Persistence for admin-only AI SDR acquisition pipeline (Phase 1)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.db.connection import connect_database, transaction
from app.db.schema import Tables

FREE_WEBMAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "yahoo.co.uk",
        "yahoo.co.in",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "msn.com",
        "icloud.com",
        "me.com",
        "aol.com",
        "proton.me",
        "protonmail.com",
        "gmx.com",
        "zoho.com",
    }
)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
        return dt.isoformat(timespec="seconds")
    return str(value)


def _map_contact(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "company_id": int(row["company_id"]),
        "full_name": str(row["full_name"]),
        "title": row.get("title"),
        "email": row.get("email"),
        "email_confidence": str(row.get("email_confidence") or "unknown"),
        "linkedin_url": row.get("linkedin_url"),
        "is_primary": bool(row.get("is_primary")),
        "created_at": _iso(row.get("created_at")),
    }


def _map_company(row: dict[str, Any]) -> dict[str, Any]:
    primary_contact = None
    if row.get("pc_id") is not None:
        primary_contact = {
            "id": int(row["pc_id"]),
            "full_name": str(row.get("pc_full_name") or ""),
            "title": row.get("pc_title"),
            "email": row.get("pc_email"),
            "email_confidence": str(row.get("pc_email_confidence") or "unknown"),
        }
    return {
        "id": int(row["id"]),
        "name": str(row["name"]),
        "domain": str(row["domain"]),
        "website_url": str(row["website_url"]),
        "country": str(row.get("country") or "OTHER"),
        "city": row.get("city"),
        "niche": str(row.get("niche") or "general"),
        "size_band": row.get("size_band"),
        "summary": row.get("summary"),
        "hiring_focus": row.get("hiring_focus"),
        "fit_score": int(row.get("fit_score") or 0),
        "icp_tier": str(row.get("icp_tier") or "tier_2"),
        "source_type": str(row.get("source_type") or "manual_import"),
        "status": str(row.get("status") or "discovered"),
        "researched_at": _iso(row.get("researched_at")),
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
        "primary_contact": primary_contact,
    }


def _map_campaign(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "name": str(row["name"]),
        "target_region": str(row.get("target_region") or "ALL"),
        "target_niche": str(row.get("target_niche") or "ALL"),
        "value_prop_angle": str(row.get("value_prop_angle") or "live_hiring_signals"),
        "daily_send_limit": int(row.get("daily_send_limit") or 25),
        "status": str(row.get("status") or "active"),
        "created_by": int(row["created_by"]) if row.get("created_by") is not None else None,
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
    }


def _map_queue_item(row: dict[str, Any]) -> dict[str, Any]:
    item = {
        "id": int(row["id"]),
        "campaign_id": int(row["campaign_id"]) if row.get("campaign_id") is not None else None,
        "company_id": int(row["company_id"]),
        "contact_id": int(row["contact_id"]) if row.get("contact_id") is not None else None,
        "recipient_email": str(row["recipient_email"]),
        "recipient_name": row.get("recipient_name"),
        "step_number": int(row.get("step_number") or 1),
        "subject": str(row["subject"]),
        "body": str(row["body"]),
        "approval_status": str(row.get("approval_status") or "pending_review"),
        "reviewed_by": int(row["reviewed_by"]) if row.get("reviewed_by") is not None else None,
        "reviewed_at": _iso(row.get("reviewed_at")),
        "sent_at": _iso(row.get("sent_at")),
        "error_message": row.get("error_message"),
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
    }
    if "company_name" in row:
        item["company_name"] = row.get("company_name")
        item["company_domain"] = row.get("company_domain")
        item["company_country"] = row.get("company_country")
        item["company_niche"] = row.get("company_niche")
        item["company_icp_tier"] = row.get("company_icp_tier")
        item["company_fit_score"] = int(row.get("company_fit_score") or 0)
    return item


def _map_suppression(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "email": row.get("email"),
        "domain": row.get("domain"),
        "reason": str(row.get("reason") or "manual_block"),
        "created_by": int(row["created_by"]) if row.get("created_by") is not None else None,
        "created_at": _iso(row.get("created_at")),
    }


# ------------------------------------------- suppression & customer guard


def is_suppressed(
    *, email: str | None = None, domain: str | None = None
) -> tuple[bool, str | None]:
    """Return (True, reason) if email/domain is blocked or belongs to an existing user."""
    email_l = str(email or "").strip().lower() or None
    domain_l = str(domain or "").strip().lower() or None
    if email_l and not domain_l and "@" in email_l:
        domain_l = email_l.split("@", 1)[1].strip().lower() or None

    if not email_l and not domain_l:
        return False, None

    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT reason
                FROM {Tables.sdr_suppression_list}
                WHERE (%s::text IS NOT NULL AND email IS NOT NULL AND LOWER(email) = %s)
                   OR (%s::text IS NOT NULL AND domain IS NOT NULL AND LOWER(domain) = %s)
                LIMIT 1
                """,
                (email_l, email_l, domain_l, domain_l),
            )
            sup_row = cur.fetchone()
            if sup_row:
                return True, str(sup_row.get("reason") or "manual_block")

            check_domain = domain_l if (domain_l and domain_l not in FREE_WEBMAIL_DOMAINS) else None
            cur.execute(
                f"""
                SELECT id
                FROM {Tables.users}
                WHERE (%s::text IS NOT NULL AND LOWER(email::text) = %s)
                   OR (%s::text IS NOT NULL AND LOWER(SPLIT_PART(email::text, '@', 2)) = %s)
                LIMIT 1
                """,
                (email_l, email_l, check_domain, check_domain),
            )
            if cur.fetchone():
                return True, "existing_customer"

    return False, None


def list_suppressions() -> list[dict[str, Any]]:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, email, domain, reason, created_by, created_at
                FROM {Tables.sdr_suppression_list}
                ORDER BY created_at DESC, id DESC
                """
            )
            return [_map_suppression(row) for row in cur.fetchall()]


def add_suppression(
    *,
    email: str | None = None,
    domain: str | None = None,
    reason: str = "manual_block",
    created_by: int | None = None,
) -> dict[str, Any]:
    email_l = str(email or "").strip().lower() or None
    domain_l = str(domain or "").strip().lower() or None
    if not email_l and not domain_l:
        raise ValueError("email or domain is required")

    with transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, email, domain, reason, created_by, created_at
                FROM {Tables.sdr_suppression_list}
                WHERE (%s::text IS NOT NULL AND email IS NOT NULL AND LOWER(email) = %s)
                   OR (%s::text IS NOT NULL AND domain IS NOT NULL AND LOWER(domain) = %s)
                LIMIT 1
                """,
                (email_l, email_l, domain_l, domain_l),
            )
            existing = cur.fetchone()
            if existing:
                row = _map_suppression(existing)
            else:
                cur.execute(
                    f"""
                    INSERT INTO {Tables.sdr_suppression_list}
                        (email, domain, reason, created_by)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, email, domain, reason, created_by, created_at
                    """,
                    (email_l, domain_l, reason, created_by),
                )
                row = _map_suppression(cur.fetchone())

            if domain_l:
                cur.execute(
                    f"""
                    UPDATE {Tables.sdr_companies}
                    SET status = 'suppressed', updated_at = NOW()
                    WHERE LOWER(domain) = %s AND status <> 'suppressed'
                    """,
                    (domain_l,),
                )
            if email_l:
                cur.execute(
                    f"""
                    UPDATE {Tables.sdr_outreach_queue}
                    SET approval_status = 'rejected',
                        error_message = COALESCE(error_message, %s),
                        updated_at = NOW()
                    WHERE LOWER(recipient_email) = %s
                      AND approval_status IN ('pending_review', 'approved')
                    """,
                    (f"Suppressed ({reason})", email_l),
                )
            if domain_l:
                cur.execute(
                    f"""
                    UPDATE {Tables.sdr_outreach_queue}
                    SET approval_status = 'rejected',
                        error_message = COALESCE(error_message, %s),
                        updated_at = NOW()
                    WHERE LOWER(SPLIT_PART(recipient_email, '@', 2)) = %s
                      AND approval_status IN ('pending_review', 'approved')
                    """,
                    (f"Suppressed ({reason})", domain_l),
                )
    return row


def remove_suppression(suppression_id: int) -> bool:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                DELETE FROM {Tables.sdr_suppression_list}
                WHERE id = %s
                RETURNING id
                """,
                (suppression_id,),
            )
            return cur.fetchone() is not None


# --------------------------------------------------------------- companies


def find_company_by_domain(domain: str) -> dict[str, Any] | None:
    dom = str(domain or "").strip().lower()
    if not dom:
        return None
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT c.*,
                       pc.id AS pc_id,
                       pc.full_name AS pc_full_name,
                       pc.title AS pc_title,
                       pc.email AS pc_email,
                       pc.email_confidence AS pc_email_confidence
                FROM {Tables.sdr_companies} c
                LEFT JOIN LATERAL (
                    SELECT id, full_name, title, email, email_confidence
                    FROM {Tables.sdr_contacts}
                    WHERE company_id = c.id
                    ORDER BY is_primary DESC,
                             CASE WHEN email IS NOT NULL THEN 0 ELSE 1 END,
                             id ASC
                    LIMIT 1
                ) pc ON TRUE
                WHERE LOWER(c.domain) = %s
                LIMIT 1
                """,
                (dom,),
            )
            row = cur.fetchone()
    return _map_company(row) if row else None


def upsert_company_by_domain(
    *,
    name: str,
    domain: str,
    website_url: str,
    country: str = "OTHER",
    city: str | None = None,
    niche: str = "general",
    size_band: str | None = None,
    summary: str | None = None,
    hiring_focus: str | None = None,
    fit_score: int = 0,
    icp_tier: str = "tier_2",
    source_type: str = "manual_import",
    status: str = "discovered",
) -> tuple[dict[str, Any], bool]:
    dom = str(domain).strip().lower()
    with transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id FROM {Tables.sdr_companies}
                WHERE LOWER(domain) = %s
                LIMIT 1
                """,
                (dom,),
            )
            existing = cur.fetchone()
            if existing:
                cid = int(existing["id"])
                cur.execute(
                    f"""
                    SELECT * FROM {Tables.sdr_companies} WHERE id = %s
                    """,
                    (cid,),
                )
                return _map_company(cur.fetchone()), False

            cur.execute(
                f"""
                INSERT INTO {Tables.sdr_companies}
                    (name, domain, website_url, country, city, niche, size_band,
                     summary, hiring_focus, fit_score, icp_tier, source_type, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    name[:200],
                    dom[:200],
                    website_url[:500],
                    country,
                    city[:120] if city else None,
                    niche,
                    size_band[:40] if size_band else None,
                    summary,
                    hiring_focus,
                    int(fit_score),
                    icp_tier,
                    source_type[:64],
                    status,
                ),
            )
            return _map_company(cur.fetchone()), True


def update_company_research(
    company_id: int,
    *,
    country: str,
    niche: str,
    summary: str | None,
    hiring_focus: str | None,
    fit_score: int,
    icp_tier: str,
    status: str = "researched",
) -> dict[str, Any] | None:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE {Tables.sdr_companies}
                SET country = %s,
                    niche = %s,
                    summary = %s,
                    hiring_focus = %s,
                    fit_score = %s,
                    icp_tier = %s,
                    status = CASE WHEN status IN ('contacted', 'replied', 'converted', 'suppressed') THEN status ELSE %s END,
                    researched_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                RETURNING *
                """,
                (
                    country,
                    niche,
                    summary,
                    hiring_focus,
                    int(fit_score),
                    icp_tier,
                    status,
                    company_id,
                ),
            )
            row = cur.fetchone()
    return _map_company(row) if row else None


def set_company_status(company_id: int, status: str) -> None:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE {Tables.sdr_companies}
                SET status = %s, updated_at = NOW()
                WHERE id = %s
                """,
                (status, company_id),
            )


def get_company(company_id: int) -> dict[str, Any] | None:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT c.*,
                       pc.id AS pc_id,
                       pc.full_name AS pc_full_name,
                       pc.title AS pc_title,
                       pc.email AS pc_email,
                       pc.email_confidence AS pc_email_confidence
                FROM {Tables.sdr_companies} c
                LEFT JOIN LATERAL (
                    SELECT id, full_name, title, email, email_confidence
                    FROM {Tables.sdr_contacts}
                    WHERE company_id = c.id
                    ORDER BY is_primary DESC,
                             CASE WHEN email IS NOT NULL THEN 0 ELSE 1 END,
                             id ASC
                    LIMIT 1
                ) pc ON TRUE
                WHERE c.id = %s
                LIMIT 1
                """,
                (company_id,),
            )
            row = cur.fetchone()
    return _map_company(row) if row else None


def list_companies(
    *,
    status: str | None = None,
    country: str | None = None,
    niche: str | None = None,
    icp_tier: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("c.status = %s")
        params.append(status.strip().lower())
    if country:
        clauses.append("c.country = %s")
        params.append(country.strip().upper())
    if niche:
        clauses.append("c.niche = %s")
        params.append(niche.strip().lower())
    if icp_tier:
        clauses.append("c.icp_tier = %s")
        params.append(icp_tier.strip().lower())
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(c.name ILIKE %s OR c.domain ILIKE %s OR COALESCE(c.hiring_focus, '') ILIKE %s)")
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    safe_page = max(1, int(page))
    safe_size = max(1, min(int(page_size), 100))
    offset = (safe_page - 1) * safe_size

    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT COUNT(*)::int AS total FROM {Tables.sdr_companies} c {where_sql}",
                tuple(params),
            )
            total = int((cur.fetchone() or {}).get("total") or 0)
            cur.execute(
                f"""
                SELECT c.*,
                       pc.id AS pc_id,
                       pc.full_name AS pc_full_name,
                       pc.title AS pc_title,
                       pc.email AS pc_email,
                       pc.email_confidence AS pc_email_confidence
                FROM {Tables.sdr_companies} c
                LEFT JOIN LATERAL (
                    SELECT id, full_name, title, email, email_confidence
                    FROM {Tables.sdr_contacts}
                    WHERE company_id = c.id
                    ORDER BY is_primary DESC,
                             CASE WHEN email IS NOT NULL THEN 0 ELSE 1 END,
                             id ASC
                    LIMIT 1
                ) pc ON TRUE
                {where_sql}
                ORDER BY c.fit_score DESC, c.id DESC
                LIMIT %s OFFSET %s
                """,
                (*params, safe_size, offset),
            )
            rows = cur.fetchall() or []

    return {
        "items": [_map_company(r) for r in rows],
        "total": total,
        "page": safe_page,
        "page_size": safe_size,
    }


def list_companies_for_research(
    *, company_ids: list[int] | None = None, limit: int = 10
) -> list[dict[str, Any]]:
    cap = max(1, min(int(limit), 50))
    with connect_database() as conn:
        with conn.cursor() as cur:
            if company_ids:
                cur.execute(
                    f"""
                    SELECT * FROM {Tables.sdr_companies}
                    WHERE id = ANY(%s) AND status <> 'suppressed'
                    ORDER BY id ASC
                    """,
                    (company_ids,),
                )
            else:
                cur.execute(
                    f"""
                    SELECT * FROM {Tables.sdr_companies}
                    WHERE status = 'discovered'
                    ORDER BY id ASC
                    LIMIT %s
                    """,
                    (cap,),
                )
            return [_map_company(r) for r in (cur.fetchall() or [])]


def list_companies_for_drafting(
    *, company_ids: list[int] | None = None, limit: int = 10
) -> list[dict[str, Any]]:
    cap = max(1, min(int(limit), 50))
    with connect_database() as conn:
        with conn.cursor() as cur:
            if company_ids:
                cur.execute(
                    f"""
                    SELECT * FROM {Tables.sdr_companies}
                    WHERE id = ANY(%s) AND status <> 'suppressed'
                    ORDER BY fit_score DESC, id ASC
                    """,
                    (company_ids,),
                )
            else:
                cur.execute(
                    f"""
                    SELECT * FROM {Tables.sdr_companies}
                    WHERE status = 'researched'
                      AND icp_tier IN ('tier_1', 'tier_2')
                    ORDER BY CASE icp_tier WHEN 'tier_1' THEN 0 ELSE 1 END,
                             fit_score DESC,
                             id ASC
                    LIMIT %s
                    """,
                    (cap,),
                )
            return [_map_company(r) for r in (cur.fetchall() or [])]


# --------------------------------------------------------------- contacts


def list_contacts_for_company(company_id: int) -> list[dict[str, Any]]:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, company_id, full_name, title, email,
                       email_confidence, linkedin_url, is_primary, created_at
                FROM {Tables.sdr_contacts}
                WHERE company_id = %s
                ORDER BY is_primary DESC,
                         CASE WHEN email IS NOT NULL THEN 0 ELSE 1 END,
                         id ASC
                """,
                (company_id,),
            )
            return [_map_contact(r) for r in (cur.fetchall() or [])]


def replace_or_upsert_contacts_for_company(
    company_id: int, contacts: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not contacts:
        return list_contacts_for_company(company_id)

    with transaction() as conn:
        with conn.cursor() as cur:
            has_incoming_primary = any(bool(c.get("is_primary")) for c in contacts)
            if has_incoming_primary:
                cur.execute(
                    f"""
                    UPDATE {Tables.sdr_contacts}
                    SET is_primary = FALSE
                    WHERE company_id = %s AND is_primary = TRUE
                    """,
                    (company_id,),
                )
            for idx, contact in enumerate(contacts):
                full_name = str(contact.get("full_name") or "").strip()[:160]
                if not full_name:
                    continue
                email = str(contact.get("email") or "").strip().lower() or None
                title = str(contact.get("title") or "").strip()[:160] or None
                conf = str(contact.get("email_confidence") or "unknown").strip().lower()
                if conf not in {"verified_public", "pattern_inferred", "unknown"}:
                    conf = "unknown"
                linkedin_url = str(contact.get("linkedin_url") or "").strip()[:300] or None
                is_primary = bool(contact.get("is_primary")) or (not has_incoming_primary and idx == 0)

                if email:
                    cur.execute(
                        f"""
                        INSERT INTO {Tables.sdr_contacts}
                            (company_id, full_name, title, email, email_confidence, linkedin_url, is_primary)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (company_id, LOWER(email)) WHERE email IS NOT NULL DO UPDATE
                        SET full_name = COALESCE(NULLIF(EXCLUDED.full_name, ''), {Tables.sdr_contacts}.full_name),
                            title = COALESCE(EXCLUDED.title, {Tables.sdr_contacts}.title),
                            email_confidence = EXCLUDED.email_confidence,
                            linkedin_url = COALESCE(EXCLUDED.linkedin_url, {Tables.sdr_contacts}.linkedin_url),
                            is_primary = EXCLUDED.is_primary
                        """,
                        (company_id, full_name, title, email, conf, linkedin_url, is_primary),
                    )
                else:
                    cur.execute(
                        f"""
                        SELECT id FROM {Tables.sdr_contacts}
                        WHERE company_id = %s AND LOWER(full_name) = %s
                        LIMIT 1
                        """,
                        (company_id, full_name.lower()),
                    )
                    existing = cur.fetchone()
                    if existing:
                        cur.execute(
                            f"""
                            UPDATE {Tables.sdr_contacts}
                            SET title = COALESCE(%s, title),
                                is_primary = CASE WHEN %s THEN TRUE ELSE is_primary END
                            WHERE id = %s
                            """,
                            (title, is_primary, int(existing["id"])),
                        )
                    else:
                        cur.execute(
                            f"""
                            INSERT INTO {Tables.sdr_contacts}
                                (company_id, full_name, title, email, email_confidence, linkedin_url, is_primary)
                            VALUES (%s, %s, %s, NULL, %s, %s, %s)
                            """,
                            (company_id, full_name, title, conf, linkedin_url, is_primary),
                        )
    return list_contacts_for_company(company_id)


def purge_excluded_contacts(company_id: int, excluded_locals: frozenset[str]) -> int:
    """Remove previously extracted non-sales/internal mailboxes for a company."""
    locals_list = sorted({loc.strip().lower() for loc in excluded_locals if loc.strip()})
    if not locals_list:
        return 0
    with transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                DELETE FROM {Tables.sdr_contacts}
                WHERE company_id = %s
                  AND email IS NOT NULL
                  AND LOWER(SPLIT_PART(email, '@', 1)) = ANY(%s)
                RETURNING LOWER(email) AS removed_email
                """,
                (company_id, locals_list),
            )
            removed = [str(r["removed_email"]) for r in (cur.fetchall() or []) if r.get("removed_email")]
            if removed:
                cur.execute(
                    f"""
                    UPDATE {Tables.sdr_outreach_queue}
                    SET approval_status = 'rejected',
                        error_message = COALESCE(error_message, 'Excluded non-sales mailbox removed on re-research'),
                        updated_at = NOW()
                    WHERE company_id = %s
                      AND LOWER(recipient_email) = ANY(%s)
                      AND approval_status = 'pending_review'
                    """,
                    (company_id, removed),
                )
    return len(removed)


# --------------------------------------------------------------- campaigns


def list_campaigns() -> list[dict[str, Any]]:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT * FROM {Tables.sdr_campaigns}
                ORDER BY id DESC
                """
            )
            return [_map_campaign(r) for r in (cur.fetchall() or [])]


def create_campaign(
    *,
    name: str,
    target_region: str = "ALL",
    target_niche: str = "ALL",
    value_prop_angle: str = "live_hiring_signals",
    daily_send_limit: int = 25,
    status: str = "active",
    created_by: int | None = None,
) -> dict[str, Any]:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                INSERT INTO {Tables.sdr_campaigns}
                    (name, target_region, target_niche, value_prop_angle,
                     daily_send_limit, status, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    name[:160],
                    target_region[:32],
                    target_niche[:32],
                    value_prop_angle[:80],
                    max(1, min(int(daily_send_limit), 500)),
                    status,
                    created_by,
                ),
            )
            return _map_campaign(cur.fetchone())


def get_or_create_default_campaign(*, created_by: int | None = None) -> dict[str, Any]:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT * FROM {Tables.sdr_campaigns}
                WHERE status = 'active'
                ORDER BY id ASC
                LIMIT 1
                """
            )
            row = cur.fetchone()
            if row:
                return _map_campaign(row)
    return create_campaign(
        name="Staffing Agency Outbound — Default",
        target_region="ALL",
        target_niche="ALL",
        value_prop_angle="live_hiring_signals",
        daily_send_limit=25,
        status="active",
        created_by=created_by,
    )


# --------------------------------------------------------- outreach queue


def has_existing_queue_item(*, company_id: int, step_number: int = 1) -> bool:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT 1
                FROM {Tables.sdr_outreach_queue}
                WHERE company_id = %s
                  AND step_number = %s
                  AND approval_status IN ('pending_review', 'approved', 'sent')
                LIMIT 1
                """,
                (company_id, step_number),
            )
            return cur.fetchone() is not None


def enqueue_draft(
    *,
    campaign_id: int | None,
    company_id: int,
    contact_id: int | None,
    recipient_email: str,
    recipient_name: str | None,
    step_number: int = 1,
    subject: str,
    body: str,
    conn=None,
) -> dict[str, Any]:
    def _run(cur) -> dict[str, Any]:
        cur.execute(
            f"""
            INSERT INTO {Tables.sdr_outreach_queue}
                (campaign_id, company_id, contact_id, recipient_email,
                 recipient_name, step_number, subject, body, approval_status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pending_review')
            RETURNING *
            """,
            (
                campaign_id,
                company_id,
                contact_id,
                recipient_email.strip().lower(),
                recipient_name[:160] if recipient_name else None,
                int(step_number),
                subject.strip()[:240],
                body.strip(),
            ),
        )
        return _map_queue_item(cur.fetchone())

    if conn is not None:
        with conn.cursor() as cur:
            return _run(cur)
    with connect_database() as owned_conn:
        with owned_conn.cursor() as cur:
            return _run(cur)


def list_queue(
    *,
    approval_status: str | None = None,
    company_id: int | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
    if approval_status:
        clauses.append("q.approval_status = %s")
        params.append(approval_status.strip().lower())
    if company_id is not None:
        clauses.append("q.company_id = %s")
        params.append(int(company_id))

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    safe_page = max(1, int(page))
    safe_size = max(1, min(int(page_size), 100))
    offset = (safe_page - 1) * safe_size

    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT COUNT(*)::int AS total FROM {Tables.sdr_outreach_queue} q {where_sql}",
                tuple(params),
            )
            total = int((cur.fetchone() or {}).get("total") or 0)
            cur.execute(
                f"""
                SELECT q.*,
                       c.name AS company_name,
                       c.domain AS company_domain,
                       c.country AS company_country,
                       c.niche AS company_niche,
                       c.icp_tier AS company_icp_tier,
                       c.fit_score AS company_fit_score
                FROM {Tables.sdr_outreach_queue} q
                JOIN {Tables.sdr_companies} c ON c.id = q.company_id
                {where_sql}
                ORDER BY q.created_at DESC, q.id DESC
                LIMIT %s OFFSET %s
                """,
                (*params, safe_size, offset),
            )
            rows = cur.fetchall() or []

    return {
        "items": [_map_queue_item(r) for r in rows],
        "total": total,
        "page": safe_page,
        "page_size": safe_size,
    }


def get_queue_item(item_id: int) -> dict[str, Any] | None:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT q.*,
                       c.name AS company_name,
                       c.domain AS company_domain,
                       c.country AS company_country,
                       c.niche AS company_niche,
                       c.icp_tier AS company_icp_tier,
                       c.fit_score AS company_fit_score
                FROM {Tables.sdr_outreach_queue} q
                JOIN {Tables.sdr_companies} c ON c.id = q.company_id
                WHERE q.id = %s
                LIMIT 1
                """,
                (item_id,),
            )
            row = cur.fetchone()
    return _map_queue_item(row) if row else None


def update_draft_content(
    item_id: int,
    *,
    subject: str | None = None,
    body: str | None = None,
    recipient_email: str | None = None,
) -> dict[str, Any] | None:
    sets: list[str] = []
    params: list[Any] = []
    if subject is not None:
        sets.append("subject = %s")
        params.append(subject.strip()[:240])
    if body is not None:
        sets.append("body = %s")
        params.append(body.strip())
    if recipient_email is not None:
        sets.append("recipient_email = %s")
        params.append(recipient_email.strip().lower())
    if not sets:
        return get_queue_item(item_id)
    sets.append("updated_at = NOW()")
    params.append(item_id)

    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE {Tables.sdr_outreach_queue}
                SET {', '.join(sets)}
                WHERE id = %s
                RETURNING id
                """,
                tuple(params),
            )
            if not cur.fetchone():
                return None
    return get_queue_item(item_id)


def set_approval_status(
    item_id: int,
    *,
    approval_status: str,
    reviewed_by: int | None = None,
) -> dict[str, Any] | None:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE {Tables.sdr_outreach_queue}
                SET approval_status = %s,
                    reviewed_by = %s,
                    reviewed_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                RETURNING id
                """,
                (approval_status, reviewed_by, item_id),
            )
            if not cur.fetchone():
                return None
    return get_queue_item(item_id)


def list_approved_ready_to_send(*, limit: int = 25) -> list[dict[str, Any]]:
    cap = max(1, min(int(limit), 200))
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT q.*,
                       c.name AS company_name,
                       c.domain AS company_domain,
                       c.country AS company_country,
                       c.niche AS company_niche,
                       c.icp_tier AS company_icp_tier,
                       c.fit_score AS company_fit_score
                FROM {Tables.sdr_outreach_queue} q
                JOIN {Tables.sdr_companies} c ON c.id = q.company_id
                WHERE q.approval_status = 'approved'
                  AND c.status <> 'suppressed'
                ORDER BY q.reviewed_at ASC NULLS LAST, q.id ASC
                LIMIT %s
                """,
                (cap,),
            )
            return [_map_queue_item(r) for r in (cur.fetchall() or [])]


def mark_queue_sent(item_id: int) -> dict[str, Any] | None:
    with transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE {Tables.sdr_outreach_queue}
                SET approval_status = 'sent',
                    sent_at = NOW(),
                    error_message = NULL,
                    updated_at = NOW()
                WHERE id = %s
                RETURNING company_id
                """,
                (item_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            cur.execute(
                f"""
                UPDATE {Tables.sdr_companies}
                SET status = CASE WHEN status IN ('replied', 'converted', 'suppressed') THEN status ELSE 'contacted' END,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (int(row["company_id"]),),
            )
    return get_queue_item(item_id)


def mark_queue_failed(item_id: int, error_message: str) -> dict[str, Any] | None:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE {Tables.sdr_outreach_queue}
                SET approval_status = 'failed',
                    error_message = %s,
                    updated_at = NOW()
                WHERE id = %s
                RETURNING id
                """,
                (str(error_message or "")[:400], item_id),
            )
            if not cur.fetchone():
                return None
    return get_queue_item(item_id)


def count_sent_today() -> int:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT COUNT(*)::int AS n
                FROM {Tables.sdr_outreach_queue}
                WHERE approval_status = 'sent'
                  AND sent_at >= DATE_TRUNC('day', NOW() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
                """
            )
            row = cur.fetchone() or {}
            return int(row.get("n") or 0)


def get_overview_stats() -> dict[str, Any]:
    company_counts = {
        "discovered": 0,
        "researched": 0,
        "queued": 0,
        "contacted": 0,
        "replied": 0,
        "converted": 0,
        "suppressed": 0,
    }
    queue_counts = {
        "pending_review": 0,
        "approved": 0,
        "rejected": 0,
        "sent": 0,
        "failed": 0,
    }
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT status, COUNT(*)::int AS cnt
                FROM {Tables.sdr_companies}
                GROUP BY status
                """
            )
            for row in cur.fetchall() or []:
                key = str(row["status"])
                company_counts[key] = int(row["cnt"] or 0)

            cur.execute(
                f"""
                SELECT approval_status, COUNT(*)::int AS cnt
                FROM {Tables.sdr_outreach_queue}
                GROUP BY approval_status
                """
            )
            for row in cur.fetchall() or []:
                key = str(row["approval_status"])
                queue_counts[key] = int(row["cnt"] or 0)

            cur.execute(
                f"SELECT COUNT(*)::int AS cnt FROM {Tables.sdr_suppression_list}"
            )
            suppression_entries = int((cur.fetchone() or {}).get("cnt") or 0)

            cur.execute(
                f"""
                SELECT daily_send_limit
                FROM {Tables.sdr_campaigns}
                WHERE status = 'active'
                ORDER BY id ASC
                LIMIT 1
                """
            )
            camp_row = cur.fetchone()
            daily_limit = int(camp_row["daily_send_limit"]) if camp_row else 25

    sent_today = count_sent_today()
    return {
        "discovered": company_counts["discovered"],
        "researched": company_counts["researched"],
        "queued": company_counts["queued"],
        "contacted": company_counts["contacted"],
        "replied": company_counts["replied"],
        "converted": company_counts["converted"],
        "suppressed": company_counts["suppressed"],
        "total_companies": sum(company_counts.values()),
        "pending_review": queue_counts["pending_review"],
        "approved": queue_counts["approved"],
        "rejected": queue_counts["rejected"],
        "sent": queue_counts["sent"],
        "failed": queue_counts["failed"],
        "suppression_entries": suppression_entries,
        "sent_today": sent_today,
        "daily_limit": daily_limit,
        "remaining_today": max(0, daily_limit - sent_today),
    }
