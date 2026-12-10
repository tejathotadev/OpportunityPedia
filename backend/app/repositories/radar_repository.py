"""Radar runs (live) + durable job/vendor snapshots in Postgres.

Run *status* for an in-flight scan stays process-local so cooldown / `running`
updates stay fast. Job and vendor rows are written to Postgres so Overview and
opportunity lists survive API restarts.

History rows remain in `radar_runs` via `radar_history_repository`.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from itertools import count
from typing import Any

from psycopg.types.json import Json

from app.db.connection import connect_database, transaction
from app.db.schema import Tables

logger = logging.getLogger(__name__)

_JOB_COLUMNS = (
    "user_id",
    "run_id",
    "provider",
    "board_token",
    "board_name",
    "external_job_id",
    "title",
    "location",
    "department",
    "url",
    "posted_at",
    "updated_at",
    "requisition_id",
    "heat",
    "signal_type",
    "naics",
    "category",
    "detail",
)

_VENDOR_COLUMNS = (
    "user_id",
    "run_id",
    "provider",
    "agency_name",
    "agency_token",
    "vendor_name",
    "vendor_uei",
    "cage_code",
    "registration_status",
    "award_notice_id",
    "award_title",
    "award_url",
    "naics",
    "posted_at",
    "heat",
    "signal_type",
    "category",
)

_LOCK = threading.Lock()
_ids = count(1)

_runs: dict[int, dict[str, Any]] = {}


def _now() -> datetime:
    """Naive UTC, matching how the SQL `created_at` columns read back."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create_run(
    *,
    user_id: int,
    status: str,
    boards_run: int,
    jobs_found: int,
    notes: str | None,
) -> int:
    with _LOCK:
        run_id = next(_ids)
        _runs[run_id] = {
            "id": run_id,
            "user_id": user_id,
            "status": status,
            "boards_run": boards_run,
            "jobs_found": jobs_found,
            "new_count": 0,
            "notes": notes,
            "created_at": _now(),
            "history_id": None,
            "new_items": [],
        }

    try:
        from app.repositories import radar_history_repository

        history_id = radar_history_repository.insert_running(
            user_id=user_id, memory_run_id=run_id
        )
        with _LOCK:
            if run_id in _runs:
                _runs[run_id]["history_id"] = history_id
    except Exception:
        logger.exception(
            "radar history insert failed for user %s run %s", user_id, run_id
        )

    return run_id


def update_run(
    *,
    run_id: int,
    status: str,
    boards_run: int,
    jobs_found: int,
    notes: str | None,
    new_count: int = 0,
    new_items: list[dict[str, Any]] | None = None,
) -> None:
    """Fills in the outcome of a row reserved before the fetch began.

    `created_at` is left untouched on purpose: it records when the run was
    claimed, which is the instant the cooldown has to be measured from.
    """
    history_id: int | None = None
    with _LOCK:
        run = _runs.get(run_id)
        if run is None:
            return
        history_id = run.get("history_id")
        run.update(
            status=status,
            boards_run=boards_run,
            jobs_found=jobs_found,
            notes=notes,
            new_count=new_count,
            new_items=list(new_items or []),
        )

    if history_id:
        try:
            from app.repositories import radar_history_repository

            radar_history_repository.complete(
                history_id=int(history_id),
                status=status,
                boards_run=boards_run,
                jobs_found=jobs_found,
                new_count=new_count,
                notes=notes,
                new_items=new_items,
            )
        except Exception:
            logger.exception(
                "radar history complete failed for history_id %s", history_id
            )


def clear_user_jobs(user_id: int) -> None:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"DELETE FROM {Tables.radar_jobs} WHERE user_id = %s",
                (user_id,),
            )


def clear_user_vendors(user_id: int) -> None:
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"DELETE FROM {Tables.radar_vendors} WHERE user_id = %s",
                (user_id,),
            )


def clear_user_runs(user_id: int) -> None:
    with _LOCK:
        stale = [rid for rid, run in _runs.items() if run.get("user_id") == user_id]
        for rid in stale:
            del _runs[rid]


def clear_user_workspace(user_id: int) -> None:
    """Drop radar state for a removed / purged customer."""
    clear_user_jobs(user_id)
    clear_user_vendors(user_id)
    clear_user_runs(user_id)


def list_job_external_ids(user_id: int) -> set[str]:
    """Notice IDs currently stored, read before a run replaces them so the
    result can report what is genuinely new."""
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT external_job_id
                FROM {Tables.radar_jobs}
                WHERE user_id = %s AND external_job_id IS NOT NULL
                """,
                (user_id,),
            )
            return {str(row["external_job_id"]) for row in cur.fetchall() or []}


def insert_jobs(rows: list[tuple[Any, ...]]) -> None:
    if not rows:
        return
    with connect_database() as conn:
        _insert_jobs(conn, rows)


def insert_vendors(rows: list[tuple[Any, ...]]) -> None:
    if not rows:
        return
    with connect_database() as conn:
        _insert_vendors(conn, rows)


def replace_user_jobs_and_vendors(
    *,
    user_id: int,
    job_rows: list[tuple[Any, ...]],
    vendor_rows: list[tuple[Any, ...]],
) -> None:
    """Atomic wipe + insert for one workspace after a Radar scan."""
    with transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"DELETE FROM {Tables.radar_jobs} WHERE user_id = %s",
                (user_id,),
            )
            cur.execute(
                f"DELETE FROM {Tables.radar_vendors} WHERE user_id = %s",
                (user_id,),
            )
        if job_rows:
            _insert_jobs(conn, job_rows)
        if vendor_rows:
            _insert_vendors(conn, vendor_rows)


def _insert_jobs(conn, rows: list[tuple[Any, ...]]) -> None:
    prepared: list[tuple[Any, ...]] = []
    for values in rows:
        row = dict(zip(_JOB_COLUMNS, values, strict=True))
        detail = row.get("detail")
        prepared.append(
            (
                row["user_id"],
                row["run_id"],
                row["provider"],
                row.get("board_token"),
                row.get("board_name"),
                row.get("external_job_id"),
                row.get("title"),
                row.get("location"),
                row.get("department"),
                row.get("url"),
                row.get("posted_at"),
                row.get("updated_at"),
                row.get("requisition_id"),
                row.get("heat"),
                row.get("signal_type"),
                row.get("naics"),
                row.get("category"),
                Json(detail) if isinstance(detail, dict) else detail,
            )
        )
    with conn.cursor() as cur:
        cur.executemany(
            f"""
            INSERT INTO {Tables.radar_jobs}
              (user_id, run_id, provider, board_token, board_name, external_job_id,
               title, location, department, url, posted_at, updated_at,
               requisition_id, heat, signal_type, naics, category, detail)
            VALUES
              (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            prepared,
        )


def _insert_vendors(conn, rows: list[tuple[Any, ...]]) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            f"""
            INSERT INTO {Tables.radar_vendors}
              (user_id, run_id, provider, agency_name, agency_token, vendor_name,
               vendor_uei, cage_code, registration_status, award_notice_id,
               award_title, award_url, naics, posted_at, heat, signal_type, category)
            VALUES
              (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            rows,
        )


def latest_run(user_id: int) -> dict[str, Any] | None:
    with _LOCK:
        runs = [run for run in _runs.values() if run["user_id"] == user_id]
        if runs:
            return dict(max(runs, key=lambda run: run["id"]))

    try:
        from app.repositories import radar_history_repository

        row = radar_history_repository.latest_for_user(user_id)
        if not row:
            return None
        created = row.get("created_at")
        if isinstance(created, datetime) and created.tzinfo is not None:
            created = created.replace(tzinfo=None)
        return {
            "id": row.get("memory_run_id") or row["id"],
            "user_id": row["user_id"],
            "status": row["status"],
            "boards_run": row["boards_run"],
            "jobs_found": row["jobs_found"],
            "new_count": row["new_count"],
            "notes": row.get("notes"),
            "created_at": created,
            "new_items": row.get("new_items") or [],
        }
    except Exception:
        return None


def count_runs_since(user_id: int, since: Any) -> int:
    try:
        from app.repositories import radar_history_repository

        return radar_history_repository.count_since(user_id, since)
    except Exception:
        with _LOCK:
            return sum(
                1
                for run in _runs.values()
                if run["user_id"] == user_id and run["created_at"] >= since
            )


def list_jobs_for_user(user_id: int, *, limit: int | None = None) -> list[dict[str, Any]]:
    """Fetch workspace jobs (all rows by default; optional limit for commercial rows)."""
    with connect_database() as conn:
        with conn.cursor() as cur:
            if limit is None:
                cur.execute(
                    f"""
                    SELECT id, user_id, run_id, provider, board_token, board_name,
                           external_job_id, title, location, department, url,
                           posted_at, updated_at, requisition_id, heat, signal_type,
                           naics, category, detail, created_at
                    FROM {Tables.radar_jobs}
                    WHERE user_id = %s
                    ORDER BY
                      CASE WHEN provider = 'sam_gov' THEN 0 ELSE 1 END ASC,
                      board_name NULLS LAST,
                      title NULLS LAST
                    """,
                    (user_id,),
                )
            else:
                cur.execute(
                    f"""
                    (
                        SELECT id, user_id, run_id, provider, board_token, board_name,
                               external_job_id, title, location, department, url,
                               posted_at, updated_at, requisition_id, heat, signal_type,
                               naics, category, detail, created_at
                        FROM {Tables.radar_jobs}
                        WHERE user_id = %s AND provider = 'sam_gov'
                        ORDER BY board_name NULLS LAST, title NULLS LAST
                    )
                    UNION ALL
                    (
                        SELECT id, user_id, run_id, provider, board_token, board_name,
                               external_job_id, title, location, department, url,
                               posted_at, updated_at, requisition_id, heat, signal_type,
                               naics, category, detail, created_at
                        FROM {Tables.radar_jobs}
                        WHERE user_id = %s AND provider <> 'sam_gov'
                        ORDER BY board_name NULLS LAST, title NULLS LAST
                        LIMIT %s
                    )
                    """,
                    (user_id, user_id, max(1, int(limit))),
                )
            return [dict(row) for row in cur.fetchall() or []]


def list_vendors_for_user(user_id: int, *, limit: int | None = None) -> list[dict[str, Any]]:
    with connect_database() as conn:
        with conn.cursor() as cur:
            if limit is None:
                cur.execute(
                    f"""
                    SELECT id, user_id, run_id, provider, agency_name, agency_token,
                           vendor_name, vendor_uei, cage_code, registration_status,
                           award_notice_id, award_title, award_url, naics, posted_at,
                           heat, signal_type, category, created_at
                    FROM {Tables.radar_vendors}
                    WHERE user_id = %s
                    ORDER BY agency_name NULLS LAST, vendor_name NULLS LAST
                    """,
                    (user_id,),
                )
            else:
                cur.execute(
                    f"""
                    SELECT id, user_id, run_id, provider, agency_name, agency_token,
                           vendor_name, vendor_uei, cage_code, registration_status,
                           award_notice_id, award_title, award_url, naics, posted_at,
                           heat, signal_type, category, created_at
                    FROM {Tables.radar_vendors}
                    WHERE user_id = %s
                    ORDER BY agency_name NULLS LAST, vendor_name NULLS LAST
                    LIMIT %s
                    """,
                    (user_id, max(1, int(limit))),
                )
            return [dict(row) for row in cur.fetchall() or []]


_IN_CITY_WORDS_REGEX = (
    r"\y(india|ahmedabad|bengaluru|bangalore|chandigarh|chennai|coimbatore|"
    r"delhi|gurgaon|gurugram|hyderabad|indore|jaipur|kochi|kolkata|mumbai|"
    r"mysore|mysuru|nagpur|noida|pune|surat|thiruvananthapuram|trivandrum|"
    r"vadodara|visakhapatnam)\y"
)

_US_STATE_TRAILING_REGEX = (
    r"\y(al|ak|az|ar|ca|co|ct|dc|de|fl|ga|hi|ia|id|il|in|ks|ky|la|ma|md|"
    r"me|mi|mn|mo|ms|mt|nc|nd|ne|nh|nj|nm|nv|ny|oh|ok|or|pa|pr|ri|sc|sd|"
    r"tn|tx|ut|va|vt|wa|wi|wv|wy)[^a-z]*$"
)

_ISO_DATE_PREFIX_REGEX = r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])"


def query_jobs_page(
    *,
    user_id: int,
    providers: list[str] | None = None,
    heats: list[str] | None = None,
    signal_types: list[str] | None = None,
    board_token: str | None = None,
    search: str | None = None,
    title_match: str | None = None,
    locations: list[str] | None = None,
    categories: list[str] | None = None,
    countries: list[str] | None = None,
    detected_within_days: int | None = None,
    deadline_within_days: int | None = None,
    sort_by: str | None = None,
    sort_dir: str = "asc",
    limit: int = 25,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Filter / sort / page radar_jobs in SQL. Returns (rows, total_matching)."""
    where: list[str] = ["j.user_id = %s"]
    args: list[Any] = [user_id]

    if providers:
        where.append("lower(j.provider) = ANY(%s)")
        args.append([p.lower() for p in providers])

    if heats:
        upper = [h.upper() for h in heats]
        where.append("upper(COALESCE(j.heat, 'HOT')) = ANY(%s)")
        args.append(upper)

    if signal_types:
        where.append("upper(COALESCE(j.signal_type, '')) = ANY(%s)")
        args.append([s.upper() for s in signal_types])

    if board_token:
        where.append("j.board_token = %s")
        args.append(board_token)

    if search and search.strip():
        needle = f"%{search.strip()}%"
        where.append(
            "(j.title ILIKE %s OR j.board_name ILIKE %s OR COALESCE(j.location, '') ILIKE %s "
            "OR COALESCE(j.category, '') ILIKE %s)"
        )
        args.extend([needle, needle, needle, needle])

    if title_match and title_match.strip():
        where.append("j.title ILIKE %s")
        args.append(f"%{title_match.strip()}%")

    if locations:
        where.append("j.location = ANY(%s)")
        args.append(locations)

    if categories:
        parts = ["COALESCE(j.category, '') = ANY(%s)"]
        args.append(list(categories))
        if "Hiring" in categories:
            parts.append("upper(COALESCE(j.signal_type, '')) = 'JOB_OPENING'")
        if "Employment Services" in categories:
            parts.append(
                "(upper(COALESCE(j.signal_type, '')) <> 'JOB_OPENING' "
                "AND COALESCE(NULLIF(j.category, ''), '') = '')"
            )
        where.append("(" + " OR ".join(parts) + ")")

    if countries:
        us_clause = (
            "(lower(j.provider) = 'sam_gov' "
            "OR COALESCE(j.location, '') ILIKE '%%united states%%' "
            "OR COALESCE(j.location, '') ILIKE '%%u.s.%%' "
            "OR COALESCE(j.location, '') ~* '\\y(usa|us|america)\\y' "
            "OR (COALESCE(j.location, '') !~* %s AND COALESCE(j.location, '') ~* %s))"
        )
        in_clause = (
            "(lower(j.provider) <> 'sam_gov' "
            "AND COALESCE(j.location, '') !~* '(united states|u\\.s\\.)' "
            "AND COALESCE(j.location, '') ~* %s)"
        )
        other_clause = f"(NOT {us_clause} AND NOT {in_clause})"

        country_clauses: list[str] = []
        for code in countries:
            c = str(code).upper()
            if c == "US":
                country_clauses.append(us_clause)
                args.extend([_IN_CITY_WORDS_REGEX, _US_STATE_TRAILING_REGEX])
            elif c == "IN":
                country_clauses.append(in_clause)
                args.append(_IN_CITY_WORDS_REGEX)
            elif c == "OTHER":
                country_clauses.append(other_clause)
                args.extend(
                    [_IN_CITY_WORDS_REGEX, _US_STATE_TRAILING_REGEX, _IN_CITY_WORDS_REGEX]
                )
        if country_clauses:
            where.append("(" + " OR ".join(country_clauses) + ")")

    # Strict ISO date prefix avoids cast errors on malformed text strings.
    if detected_within_days and detected_within_days > 0:
        where.append(
            """
            (
              (
                j.posted_at ~ %s
                AND j.posted_at::timestamptz >= (NOW() - (%s * INTERVAL '1 day'))
              )
              OR (
                (j.posted_at IS NULL OR j.posted_at = '' OR j.posted_at !~ %s)
                AND j.created_at >= (NOW() - (%s * INTERVAL '1 day'))
              )
            )
            """
        )
        args.extend(
            [
                _ISO_DATE_PREFIX_REGEX,
                detected_within_days,
                _ISO_DATE_PREFIX_REGEX,
                detected_within_days,
            ]
        )

    if deadline_within_days and deadline_within_days > 0:
        where.append(
            """
            j.updated_at ~ %s
            AND j.updated_at::timestamptz::date >= CURRENT_DATE
            AND j.updated_at::timestamptz::date
                <= CURRENT_DATE + (%s * INTERVAL '1 day')
            AND upper(COALESCE(j.signal_type, '')) <> 'JOB_OPENING'
            """
        )
        args.extend([_ISO_DATE_PREFIX_REGEX, deadline_within_days])

    where_sql = " AND ".join(where)

    sort_map = {
        "title": "j.title",
        "companyName": "j.board_name",
        "location": "j.location",
        "detectedAt": "j.posted_at",
        "deadline": "j.updated_at",
        "type": "j.signal_type",
        "temperature": "j.heat",
    }
    crm_sort_keys = {"assignedToName", "outreachStatus", "lastContactedAt"}
    needs_crm_joins = sort_by in crm_sort_keys
    join_sql = ""
    if needs_crm_joins:
        join_sql = f"""
        LEFT JOIN {Tables.opportunity_assignments} oa_opp
          ON oa_opp.user_id = j.user_id
         AND oa_opp.opportunity_id = COALESCE(NULLIF(j.external_job_id, ''), j.id::text)
        LEFT JOIN {Tables.opportunity_assignments} oa_co
          ON oa_co.user_id = j.user_id
         AND j.board_token IS NOT NULL
         AND oa_co.opportunity_id IN ('company:' || j.board_token, j.board_token)
        LEFT JOIN LATERAL (
            SELECT om.sent_at
            FROM {Tables.outreach_messages} om
            WHERE om.user_id = j.user_id
              AND om.status = 'sent'
              AND (
                om.opportunity_id = COALESCE(NULLIF(j.external_job_id, ''), j.id::text)
                OR (
                  j.board_token IS NOT NULL
                  AND om.opportunity_id IN ('company:' || j.board_token, j.board_token)
                )
              )
            ORDER BY om.sent_at DESC
            LIMIT 1
        ) om_latest ON TRUE
        """

    direction = "DESC" if str(sort_dir).lower() == "desc" else "ASC"
    if sort_by == "temperature":
        order_sql = (
            f"CASE WHEN upper(COALESCE(j.heat, 'HOT')) = 'VERY_HOT' THEN 0 ELSE 1 END {direction}, "
            f"j.posted_at DESC NULLS LAST"
        )
    elif sort_by == "assignedToName":
        order_sql = (
            f"lower(COALESCE(oa_opp.assigned_to_name, oa_co.assigned_to_name)) {direction} NULLS LAST, "
            f"j.posted_at DESC NULLS LAST"
        )
    elif sort_by == "lastContactedAt":
        order_sql = (
            f"om_latest.sent_at {direction} NULLS LAST, "
            f"j.posted_at DESC NULLS LAST"
        )
    elif sort_by == "outreachStatus":
        order_sql = (
            f"(CASE WHEN om_latest.sent_at IS NOT NULL THEN 'contacted' ELSE 'not_contacted' END) {direction}, "
            f"j.posted_at DESC NULLS LAST"
        )
    elif sort_by in sort_map:
        col = sort_map[sort_by]
        order_sql = f"{col} {direction} NULLS LAST"
    else:
        order_sql = (
            "CASE WHEN upper(COALESCE(j.heat, 'HOT')) = 'VERY_HOT' THEN 0 ELSE 1 END ASC, "
            "j.posted_at DESC NULLS LAST, j.id DESC"
        )

    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))

    sql = f"""
        SELECT j.id, j.user_id, j.run_id, j.provider, j.board_token, j.board_name,
               j.external_job_id, j.title, j.location, j.department, j.url,
               j.posted_at, j.updated_at, j.requisition_id, j.heat, j.signal_type,
               j.naics, j.category, j.detail, j.created_at,
               COUNT(*) OVER() AS _total
        FROM {Tables.radar_jobs} j
        {join_sql}
        WHERE {where_sql}
        ORDER BY {order_sql}
        LIMIT %s OFFSET %s
    """
    try:
        with connect_database() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, [*args, limit, offset])
                rows = [dict(r) for r in cur.fetchall() or []]
    except Exception:
        logger.exception(
            "query_jobs_page failed user_id=%s detected_within_days=%s deadline_within_days=%s",
            user_id,
            detected_within_days,
            deadline_within_days,
        )
        raise

    total = int(rows[0]["_total"]) if rows else 0
    for row in rows:
        row.pop("_total", None)
    return rows, total


def get_job_for_user(user_id: int, external_or_id: str) -> dict[str, Any] | None:
    """Fast single-row lookup by external_job_id (preferred) or numeric id."""
    wanted = str(external_or_id or "").strip()
    if not wanted:
        return None
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, user_id, run_id, provider, board_token, board_name,
                       external_job_id, title, location, department, url,
                       posted_at, updated_at, requisition_id, heat, signal_type,
                       naics, category, detail, created_at
                FROM {Tables.radar_jobs}
                WHERE user_id = %s
                  AND (external_job_id = %s OR id::text = %s)
                ORDER BY CASE WHEN external_job_id = %s THEN 0 ELSE 1 END ASC
                LIMIT 1
                """,
                (user_id, wanted, wanted, wanted),
            )
            row = cur.fetchone()
    return dict(row) if row else None


def list_jobs_for_company(user_id: int, board_token: str) -> list[dict[str, Any]]:
    """Fetch all jobs for a single board_token without scanning the entire workspace."""
    token = str(board_token or "").strip()
    if not token:
        return []
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, user_id, run_id, provider, board_token, board_name,
                       external_job_id, title, location, department, url,
                       posted_at, updated_at, requisition_id, heat, signal_type,
                       naics, category, detail, created_at
                FROM {Tables.radar_jobs}
                WHERE user_id = %s AND board_token = %s
                ORDER BY posted_at DESC NULLS LAST, id DESC
                """,
                (user_id, token),
            )
            return [dict(r) for r in cur.fetchall() or []]


def list_agency_rollup_rows(
    user_id: int, providers: list[str]
) -> list[dict[str, Any]]:
    """SQL rollup per board_token/agency for Vendors list and Dashboard totals."""
    if not providers:
        return []
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    COALESCE(NULLIF(board_token, ''), 'unknown-agency') AS company_id,
                    MAX(COALESCE(NULLIF(board_name, ''), 'Unknown agency')) AS company_name,
                    MODE() WITHIN GROUP (
                        ORDER BY COALESCE(
                            NULLIF(category, ''),
                            CASE
                                WHEN upper(COALESCE(signal_type, '')) = 'JOB_OPENING' THEN 'Hiring'
                                ELSE 'Employment Services'
                            END
                        )
                    ) AS industry,
                    MODE() WITHIN GROUP (
                        ORDER BY COALESCE(NULLIF(location, ''), 'United States')
                    ) AS location,
                    BOOL_OR(upper(COALESCE(signal_type, '')) = 'JOB_OPENING') AS is_hiring,
                    COUNT(*)::int AS active_opportunities,
                    COUNT(*) FILTER (WHERE upper(COALESCE(heat, 'HOT')) = 'VERY_HOT')::int AS very_hot,
                    COUNT(*) FILTER (WHERE upper(COALESCE(heat, 'HOT')) <> 'VERY_HOT')::int AS hot,
                    MAX(COALESCE(NULLIF(posted_at, ''), created_at::text)) AS last_activity_at
                FROM {Tables.radar_jobs}
                WHERE user_id = %s
                  AND lower(provider) = ANY(%s)
                  AND upper(COALESCE(heat, 'HOT')) IN ('VERY_HOT', 'HOT')
                GROUP BY COALESCE(NULLIF(board_token, ''), 'unknown-agency')
                ORDER BY active_opportunities DESC, lower(MAX(COALESCE(NULLIF(board_name, ''), 'Unknown agency'))) ASC
                """,
                (user_id, [p.lower() for p in providers]),
            )
            return [dict(r) for r in cur.fetchall() or []]
