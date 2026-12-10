"""Permitted discovery & bulk ingestion for AI SDR target staffing agencies."""

from __future__ import annotations

import csv
import io
import logging
import re
import time
from typing import Any
from urllib.parse import urlparse

from app.repositories import sdr_repository
from app.repositories.sdr_repository import FREE_WEBMAIL_DOMAINS

logger = logging.getLogger("opportunitypedia.sdr")

_VALID_COUNTRIES = frozenset({"US", "UK", "IN", "OTHER"})
_VALID_NICHES = frozenset(
    {"it_tech", "healthcare", "finance", "engineering", "federal", "general"}
)
_DOMAIN_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")

_SEED_AGENCIES: list[dict[str, str]] = [
    {
        "name": "Apex Systems",
        "website_url": "https://www.apexsystems.com",
        "country": "US",
        "niche": "it_tech",
    },
    {
        "name": "Kforce",
        "website_url": "https://www.kforce.com",
        "country": "US",
        "niche": "it_tech",
    },
    {
        "name": "Insight Global",
        "website_url": "https://insightglobal.com",
        "country": "US",
        "niche": "it_tech",
    },
    {
        "name": "The Judge Group",
        "website_url": "https://www.judge.com",
        "country": "US",
        "niche": "federal",
    },
    {
        "name": "Collabera",
        "website_url": "https://www.collabera.com",
        "country": "US",
        "niche": "it_tech",
    },
    {
        "name": "Aya Healthcare",
        "website_url": "https://www.ayahealthcare.com",
        "country": "US",
        "niche": "healthcare",
    },
    {
        "name": "Aerotek",
        "website_url": "https://www.aerotek.com",
        "country": "US",
        "niche": "engineering",
    },
    {
        "name": "Hays UK",
        "website_url": "https://www.hays.co.uk",
        "country": "UK",
        "niche": "finance",
    },
    {
        "name": "Nigel Frank International",
        "website_url": "https://www.nigelfrank.com",
        "country": "UK",
        "niche": "it_tech",
    },
    {
        "name": "Michael Page UK",
        "website_url": "https://www.michaelpage.co.uk",
        "country": "UK",
        "niche": "finance",
    },
    {
        "name": "Quess Corp",
        "website_url": "https://www.quesscorp.com",
        "country": "IN",
        "niche": "it_tech",
    },
    {
        "name": "TeamLease Services",
        "website_url": "https://www.teamlease.com",
        "country": "IN",
        "niche": "general",
    },
    {
        "name": "Xpheno",
        "website_url": "https://www.xpheno.com",
        "country": "IN",
        "niche": "engineering",
    },
    {
        "name": "CIEL HR",
        "website_url": "https://www.cielhr.com",
        "country": "IN",
        "niche": "general",
    },
]


def normalize_website_and_domain(raw_url: str) -> tuple[str, str] | None:
    text = str(raw_url or "").strip()
    if not text:
        return None
    if "://" not in text:
        text = f"https://{text}"
    parsed = urlparse(text)
    host = (parsed.hostname or "").strip().lower()
    if host.startswith("www."):
        host = host[4:]
    if not host or host in FREE_WEBMAIL_DOMAINS or not _DOMAIN_RE.fullmatch(host):
        return None
    scheme = parsed.scheme if parsed.scheme in {"http", "https"} else "https"
    return f"{scheme}://{host}", host


def normalize_country(raw: str | None) -> str:
    val = str(raw or "").strip().upper()
    if val in {"US", "USA", "UNITED STATES"}:
        return "US"
    if val in {"UK", "GB", "UNITED KINGDOM"}:
        return "UK"
    if val in {"IN", "IND", "INDIA"}:
        return "IN"
    return val if val in _VALID_COUNTRIES else "OTHER"


def normalize_niche(raw: str | None) -> str:
    val = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "it": "it_tech",
        "tech": "it_tech",
        "technology": "it_tech",
        "software": "it_tech",
        "health": "healthcare",
        "medical": "healthcare",
        "accounting": "finance",
        "fin": "finance",
        "gov": "federal",
        "government": "federal",
    }
    mapped = aliases.get(val, val)
    return mapped if mapped in _VALID_NICHES else "general"


def _parse_csv_records(csv_text: str) -> list[dict[str, Any]]:
    cleaned = str(csv_text or "").strip()
    if not cleaned:
        return []
    reader = csv.DictReader(io.StringIO(cleaned))
    records: list[dict[str, Any]] = []
    for row in reader:
        norm = {str(k or "").strip().lower(): (v or "").strip() for k, v in row.items() if k}
        records.append(
            {
                "name": norm.get("name") or norm.get("company") or norm.get("agency_name") or "",
                "website_url": norm.get("website_url")
                or norm.get("website")
                or norm.get("url")
                or norm.get("domain")
                or "",
                "country": norm.get("country") or "OTHER",
                "city": norm.get("city") or None,
                "niche": norm.get("niche") or "general",
                "size_band": norm.get("size_band") or None,
                "contact_name": norm.get("contact_name") or norm.get("full_name") or None,
                "contact_title": norm.get("contact_title") or norm.get("title") or None,
                "contact_email": norm.get("contact_email") or norm.get("email") or None,
            }
        )
    return records


def import_agencies(
    *,
    records: list[dict[str, Any]] | None = None,
    csv_text: str | None = None,
    source_type: str = "manual_import",
) -> dict[str, Any]:
    started = time.perf_counter()
    rows: list[dict[str, Any]] = list(records or [])
    if csv_text:
        rows.extend(_parse_csv_records(csv_text))

    imported = 0
    duplicates_skipped = 0
    suppressed_skipped = 0
    invalid_skipped = 0
    items: list[dict[str, Any]] = []
    seen_domains: set[str] = set()

    for raw in rows:
        if not isinstance(raw, dict):
            invalid_skipped += 1
            continue
        raw_url = str(
            raw.get("website_url")
            or raw.get("website")
            or raw.get("url")
            or raw.get("domain")
            or ""
        ).strip()
        parsed = normalize_website_and_domain(raw_url)
        if not parsed:
            invalid_skipped += 1
            continue
        website_url, domain = parsed
        if domain in seen_domains:
            duplicates_skipped += 1
            continue
        seen_domains.add(domain)

        contact_email_raw = str(raw.get("contact_email") or raw.get("email") or "").strip().lower()
        contact_email = contact_email_raw if _EMAIL_RE.fullmatch(contact_email_raw) else None
        if contact_email and contact_email.split("@", 1)[1] in FREE_WEBMAIL_DOMAINS:
            contact_email = None

        suppressed, _reason = sdr_repository.is_suppressed(
            email=contact_email,
            domain=domain,
        )
        if suppressed:
            suppressed_skipped += 1
            continue

        name = str(raw.get("name") or raw.get("company") or "").strip()
        if not name:
            name = domain.split(".")[0].replace("-", " ").title()

        company, created = sdr_repository.upsert_company_by_domain(
            name=name,
            domain=domain,
            website_url=website_url,
            country=normalize_country(raw.get("country")),
            city=str(raw.get("city") or "").strip() or None,
            niche=normalize_niche(raw.get("niche")),
            size_band=str(raw.get("size_band") or "").strip() or None,
            source_type=source_type,
            status="discovered",
        )
        if not created:
            duplicates_skipped += 1
            continue

        contact_name = str(raw.get("contact_name") or raw.get("full_name") or "").strip()
        contact_title = str(raw.get("contact_title") or raw.get("title") or "").strip() or None
        if contact_name or contact_email:
            email_domain = contact_email.split("@", 1)[1] if contact_email else ""
            confidence = "verified_public" if email_domain == domain else "unknown"
            contacts = sdr_repository.replace_or_upsert_contacts_for_company(
                int(company["id"]),
                [
                    {
                        "full_name": contact_name or f"{company['name']} Team",
                        "title": contact_title,
                        "email": contact_email,
                        "email_confidence": confidence,
                        "is_primary": True,
                    }
                ],
            )
            if contacts:
                company = sdr_repository.get_company(int(company["id"])) or company

        imported += 1
        items.append(company)

    duration_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "sdr.discover source=%s imported=%s duplicates=%s suppressed=%s invalid=%s duration_ms=%.1f",
        source_type,
        imported,
        duplicates_skipped,
        suppressed_skipped,
        invalid_skipped,
        duration_ms,
    )
    return {
        "imported": imported,
        "duplicates_skipped": duplicates_skipped,
        "suppressed_skipped": suppressed_skipped,
        "invalid_skipped": invalid_skipped,
        "items": items,
    }


def import_seed_catalog() -> dict[str, Any]:
    return import_agencies(records=_SEED_AGENCIES, source_type="seed_catalog")
