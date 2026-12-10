"""Persist Assign-to-me ownership for tenders and commercial companies."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.db.connection import connect_database
from app.db.schema import Tables


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat(timespec="seconds")
    return str(value)


def _ensure_table(_cur) -> None:
    """No-op: table schema is managed through migrations."""
    pass


def upsert(
    *,
    user_id: int,
    opportunity_id: str,
    assigned_to_id: int,
    assigned_to_name: str,
    conn=None,
) -> dict[str, Any]:
    def _run(cur) -> dict[str, Any]:
        cur.execute(
            f"""
            INSERT INTO {Tables.opportunity_assignments}
                (user_id, opportunity_id, assigned_to_id, assigned_to_name)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (user_id, opportunity_id) DO UPDATE SET
                assigned_to_id = EXCLUDED.assigned_to_id,
                assigned_to_name = EXCLUDED.assigned_to_name,
                assigned_at = now()
            RETURNING opportunity_id, assigned_to_id, assigned_to_name, assigned_at
            """,
            (user_id, opportunity_id, assigned_to_id, assigned_to_name.strip()),
        )
        row = cur.fetchone()
        return _map(row)

    if conn is not None:
        with conn.cursor() as cur:
            return _run(cur)
    with connect_database() as owned:
        with owned.cursor() as cur:
            return _run(cur)


def delete(*, user_id: int, opportunity_id: str, conn=None) -> None:
    def _run(cur) -> None:
        cur.execute(
            f"""
            DELETE FROM {Tables.opportunity_assignments}
            WHERE user_id = %s AND opportunity_id = %s
            """,
            (user_id, opportunity_id),
        )

    if conn is not None:
        with conn.cursor() as cur:
            _run(cur)
        return
    with connect_database() as owned:
        with owned.cursor() as cur:
            _run(cur)


def get(*, user_id: int, opportunity_id: str) -> dict[str, Any] | None:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT opportunity_id, assigned_to_id, assigned_to_name, assigned_at
                FROM {Tables.opportunity_assignments}
                WHERE user_id = %s AND opportunity_id = %s
                LIMIT 1
                """,
                (user_id, opportunity_id),
            )
            row = cur.fetchone()
    return _map(row) if row else None


def map_for_user(user_id: int) -> dict[str, dict[str, Any]]:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT opportunity_id, assigned_to_id, assigned_to_name, assigned_at
                FROM {Tables.opportunity_assignments}
                WHERE user_id = %s
                """,
                (user_id,),
            )
            rows = cur.fetchall() or []
    return {str(row["opportunity_id"]): _map(row) for row in rows}


def count_by_company(user_id: int) -> dict[str, int]:
    """Return company/agency_id -> assigned opportunity count across workspace."""
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    CASE
                        WHEN oa.opportunity_id LIKE 'company:%%' THEN substring(oa.opportunity_id from 9)
                        ELSE COALESCE(NULLIF(j.board_token, ''), oa.opportunity_id)
                    END AS company_key,
                    COUNT(*)::int AS cnt
                FROM {Tables.opportunity_assignments} oa
                LEFT JOIN (
                    SELECT DISTINCT ON (user_id, external_job_id)
                           user_id, external_job_id, board_token
                    FROM {Tables.radar_jobs}
                    WHERE user_id = %s AND external_job_id IS NOT NULL
                ) j
                  ON j.user_id = oa.user_id
                 AND j.external_job_id = oa.opportunity_id
                WHERE oa.user_id = %s
                GROUP BY 1
                """,
                (user_id, user_id),
            )
            rows = cur.fetchall() or []
    return {str(r["company_key"]): int(r["cnt"] or 0) for r in rows if r.get("company_key")}


def _map(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "opportunityId": str(row["opportunity_id"]),
        "assignedToId": str(row["assigned_to_id"]),
        "assignedToName": row.get("assigned_to_name") or "",
        "assignedAt": _iso(row.get("assigned_at")),
    }
