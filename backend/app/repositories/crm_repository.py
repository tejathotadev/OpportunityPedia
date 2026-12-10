"""Persistence for per-opportunity CRM notes/follow-ups and workspace saved views."""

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


def _map_crm_state(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "opportunityId": str(row["opportunity_id"]),
        "notes": row.get("notes"),
        "followUpAt": _iso(row.get("follow_up_at")),
        "updatedBy": str(row["updated_by"]) if row.get("updated_by") is not None else None,
        "updatedAt": _iso(row.get("updated_at")),
    }


def _map_saved_view(row: dict[str, Any]) -> dict[str, Any]:
    filters = row.get("filters")
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "scope": str(row.get("scope") or "opportunities"),
        "filters": dict(filters) if isinstance(filters, dict) else {},
        "createdBy": str(row["created_by"]) if row.get("created_by") is not None else None,
        "createdAt": _iso(row.get("created_at")),
    }


def map_states_for_user(user_id: int) -> dict[str, dict[str, Any]]:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT opportunity_id, notes, follow_up_at, updated_by, updated_at
                FROM {Tables.opportunity_crm_states}
                WHERE user_id = %s
                """,
                (user_id,),
            )
            return {
                str(row["opportunity_id"]): _map_crm_state(row)
                for row in cur.fetchall()
            }


def upsert_note(
    *,
    user_id: int,
    opportunity_id: str,
    notes: str | None,
    updated_by: int | None = None,
    conn=None,
) -> dict[str, Any]:
    def _run(cur) -> dict[str, Any]:
        cur.execute(
            f"""
            INSERT INTO {Tables.opportunity_crm_states}
                (user_id, opportunity_id, notes, updated_by)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (user_id, opportunity_id) DO UPDATE
            SET notes = EXCLUDED.notes,
                updated_by = EXCLUDED.updated_by,
                updated_at = NOW()
            RETURNING opportunity_id, notes, follow_up_at, updated_by, updated_at
            """,
            (user_id, opportunity_id, notes, updated_by),
        )
        return _map_crm_state(cur.fetchone())

    if conn is not None:
        with conn.cursor() as cur:
            return _run(cur)
    with connect_database() as owned_conn:
        with owned_conn.cursor() as cur:
            return _run(cur)


def upsert_follow_up(
    *,
    user_id: int,
    opportunity_id: str,
    follow_up_at: datetime | None,
    updated_by: int | None = None,
    conn=None,
) -> dict[str, Any]:
    def _run(cur) -> dict[str, Any]:
        cur.execute(
            f"""
            INSERT INTO {Tables.opportunity_crm_states}
                (user_id, opportunity_id, follow_up_at, updated_by)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (user_id, opportunity_id) DO UPDATE
            SET follow_up_at = EXCLUDED.follow_up_at,
                updated_by = EXCLUDED.updated_by,
                updated_at = NOW()
            RETURNING opportunity_id, notes, follow_up_at, updated_by, updated_at
            """,
            (user_id, opportunity_id, follow_up_at, updated_by),
        )
        return _map_crm_state(cur.fetchone())

    if conn is not None:
        with conn.cursor() as cur:
            return _run(cur)
    with connect_database() as owned_conn:
        with owned_conn.cursor() as cur:
            return _run(cur)


def clear_follow_up(
    *,
    user_id: int,
    opportunity_id: str,
    updated_by: int | None = None,
    conn=None,
) -> None:
    def _run(cur) -> None:
        cur.execute(
            f"""
            UPDATE {Tables.opportunity_crm_states}
            SET follow_up_at = NULL,
                updated_by = COALESCE(%s, updated_by),
                updated_at = NOW()
            WHERE user_id = %s AND opportunity_id = %s AND follow_up_at IS NOT NULL
            """,
            (updated_by, user_id, opportunity_id),
        )

    if conn is not None:
        with conn.cursor() as cur:
            _run(cur)
        return
    with connect_database() as owned_conn:
        with owned_conn.cursor() as cur:
            _run(cur)


def list_saved_views(user_id: int) -> list[dict[str, Any]]:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, user_id, created_by, name, scope, filters, created_at
                FROM {Tables.saved_views}
                WHERE user_id = %s
                ORDER BY created_at DESC, id DESC
                """,
                (user_id,),
            )
            return [_map_saved_view(row) for row in cur.fetchall()]


def create_saved_view(
    *,
    user_id: int,
    created_by: int | None,
    name: str,
    scope: str = "opportunities",
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from psycopg.types.json import Json

    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                INSERT INTO {Tables.saved_views}
                    (user_id, created_by, name, scope, filters)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id, user_id, created_by, name, scope, filters, created_at
                """,
                (user_id, created_by, name, scope or "opportunities", Json(filters or {})),
            )
            return _map_saved_view(cur.fetchone())


def delete_saved_view(*, user_id: int, view_id: int) -> bool:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                DELETE FROM {Tables.saved_views}
                WHERE id = %s AND user_id = %s
                RETURNING id
                """,
                (view_id, user_id),
            )
            return cur.fetchone() is not None
