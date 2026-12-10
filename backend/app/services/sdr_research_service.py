"""Public website research, contact extraction & ICP scoring for AI SDR targets."""

from __future__ import annotations

import concurrent.futures
import html
from html.parser import HTMLParser
import logging
import re
import threading
import time
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from app.repositories import sdr_repository

logger = logging.getLogger("opportunitypedia.sdr")

_BOT_USER_AGENT = "OpportunityPedia-ResearchBot/1.0 (+https://opportunitypedia.com)"
_HTTP_TIMEOUT = httpx.Timeout(6.0, connect=4.0, read=6.0)
_MAX_HTML_CHARS = 3_000_000
_MAX_PAGES_PER_DOMAIN = 2
_RESEARCH_MAX_WORKERS = 6
_INTERNAL_HINTS = ("/about", "/about-us", "/contact", "/contact-us", "/team", "/leadership")
_SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "template"})
_ASSET_EXTS = (
    ".css",
    ".js",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".ico",
    ".woff",
    ".woff2",
    ".ttf",
    ".pdf",
    ".zip",
)

_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_COMPANY_IDS: set[int] = set()

_STAFFING_KEYWORDS = (
    "staffing",
    "recruiting",
    "recruitment",
    "talent acquisition",
    "talent solutions",
    "workforce solutions",
    "headhunting",
    "executive search",
    "contract staffing",
    "direct hire",
    "temp-to-hire",
    "placement agency",
    "it staffing",
    "technical recruiting",
)

_NICHE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "federal": (
        "federal",
        "govcon",
        "cleared",
        "security clearance",
        "dod",
        "government contracting",
        "public sector",
        "defense",
    ),
    "healthcare": (
        "healthcare",
        "nursing",
        "travel nurse",
        "allied health",
        "clinical",
        "medical staffing",
        "hospital",
        "pharma",
        "life sciences",
    ),
    "finance": (
        "accounting",
        "finance",
        "financial services",
        "cpa",
        "audit",
        "tax",
        "fintech",
        "banking",
    ),
    "engineering": (
        "engineering",
        "manufacturing",
        "aerospace",
        "automotive",
        "mechanical",
        "electrical",
        "civil engineering",
        "semiconductor",
    ),
    "it_tech": (
        "software",
        "technology",
        "it staffing",
        "cybersecurity",
        "cloud",
        "devops",
        "data engineering",
        "ai",
        "machine learning",
        "erp",
        "sap",
        "salesforce",
    ),
}

_EXCLUDED_EMAIL_LOCAL = frozenset(
    {
        "noreply",
        "no-reply",
        "donotreply",
        "do-not-reply",
        "mailer-daemon",
        "postmaster",
        "webmaster",
        "support",
        "help",
        "helpdesk",
        "privacy",
        "dpo",
        "gdpr",
        "security",
        "abuse",
        "admin",
        "careers",
        "jobs",
        "apply",
        "resumes",
        "resume",
        "recruiting",
        "recruitment",
        "talent",
        "hr",
        "leaverequest",
        "leave",
        "payroll",
        "billing",
        "accounts",
        "accounting",
        "finance",
        "legal",
        "compliance",
        "feedback",
        "media",
        "press",
        "unsubscribe",
    }
)
_EXCLUDED_EMAIL_PREFIXES = ("noreply", "no-reply", "donotreply", "do-not-reply", "leaverequest")
_SALES_ROLE_LOCAL = frozenset(
    {"sales", "partnerships", "partner", "bd", "business", "growth"}
)
_GENERIC_ROLE_LOCAL = frozenset(
    {"info", "contact", "hello", "inquiries", "team", "engage", "office", "general"}
)
_LEADERSHIP_TITLES = (
    "Chief Executive Officer",
    "CEO",
    "Founder",
    "Co-Founder",
    "Managing Partner",
    "Managing Director",
    "President",
    "VP of Sales",
    "VP Sales",
    "VP",
    "Vice President",
    "Director of Recruiting",
    "Director of Staffing",
    "Director",
    "Head of Business Development",
    "Business Development",
)


class _PageParser(HTMLParser):
    """Linear-time HTML parser avoiding regex backtracking on large WordPress pages."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_stack: list[str] = []
        self.chunks: list[str] = []
        self.links: list[str] = []
        self.mailto_emails: list[str] = []
        self.meta_description: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "body":
            self._skip_stack.clear()
            return
        if t in _SKIP_TAGS:
            self._skip_stack.append(t)
            return
        if self._skip_stack:
            return
        if t == "a":
            for k, v in attrs:
                if k.lower() == "href" and v:
                    val = v.strip()
                    if val.lower().startswith("mailto:"):
                        addr = val[7:].split("?", 1)[0].strip().lower()
                        if addr:
                            self.mailto_emails.append(addr)
                    else:
                        self.links.append(val)
                    break
        elif t == "meta" and self.meta_description is None:
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            if attr_map.get("name", "").strip().lower() == "description":
                content = attr_map.get("content", "").strip()
                if len(content) >= 20:
                    self.meta_description = content[:400]

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "meta" and self.meta_description is None:
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            if attr_map.get("name", "").strip().lower() == "description":
                content = attr_map.get("content", "").strip()
                if len(content) >= 20:
                    self.meta_description = content[:400]

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _SKIP_TAGS and t in self._skip_stack:
            idx = len(self._skip_stack) - 1 - self._skip_stack[::-1].index(t)
            del self._skip_stack[idx:]

    def handle_data(self, data: str) -> None:
        if self._skip_stack:
            return
        stripped = data.strip()
        if stripped:
            self.chunks.append(stripped)


def _parse_html_page(raw_html: str) -> tuple[str, str | None, list[str], list[str]]:
    parser = _PageParser()
    try:
        parser.feed(raw_html[:_MAX_HTML_CHARS])
        parser.close()
    except Exception:
        pass
    text = re.sub(r"\s+", " ", " ".join(parser.chunks)).strip()
    return text, parser.meta_description, parser.links, parser.mailto_emails


def _pick_internal_urls(base_url: str, domain: str, links: list[str]) -> list[str]:
    found: list[str] = []
    seen = {base_url.rstrip("/")}
    for href in links:
        href_l = href.strip()
        if not href_l or href_l.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        full = urljoin(base_url, href_l).split("#", 1)[0].split("?", 1)[0].rstrip("/")
        parsed = urlparse(full)
        host = (parsed.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if host != domain:
            continue
        path_l = (parsed.path or "/").lower()
        if path_l.endswith(_ASSET_EXTS) or any(
            bad in path_l for bad in ("/wp-content/", "/wp-includes/", "/wp-json/")
        ):
            continue
        if any(hint in path_l for hint in _INTERNAL_HINTS) and full not in seen:
            seen.add(full)
            found.append(full)
            if len(found) >= _MAX_PAGES_PER_DOMAIN - 1:
                break
    return found


def _detect_country(domain: str, text: str, current: str) -> str:
    if current in {"US", "UK", "IN"}:
        return current
    dom_l = domain.lower()
    if dom_l.endswith((".co.uk", ".uk")):
        return "UK"
    if dom_l.endswith((".in", ".co.in")):
        return "IN"
    if dom_l.endswith(".us"):
        return "US"

    low = text.lower()
    uk_hits = sum(1 for kw in ("united kingdom", "london", "manchester", "birmingham", "+44") if kw in low)
    in_hits = sum(
        1
        for kw in ("india", "bengaluru", "bangalore", "hyderabad", "mumbai", "pune", "chennai", "+91")
        if kw in low
    )
    us_hits = sum(
        1
        for kw in ("united states", "usa", "new york", "chicago", "austin", "atlanta", "san francisco", "california", "texas")
        if kw in low
    )
    best_country, best_score = max(
        [("UK", uk_hits), ("IN", in_hits), ("US", us_hits)],
        key=lambda pair: pair[1],
    )
    return best_country if best_score > 0 else "OTHER"


def _detect_niche(text: str, fallback: str) -> tuple[str, list[str]]:
    low = text.lower()
    scores: dict[str, int] = {}
    matched_terms: list[str] = []
    for niche, keywords in _NICHE_KEYWORDS.items():
        hits = [kw for kw in keywords if re.search(rf"\b{re.escape(kw)}\b", low)]
        if hits:
            scores[niche] = len(hits)
            matched_terms.extend(hits[:3])

    if not scores:
        niche = fallback if fallback in _NICHE_KEYWORDS else "general"
        return niche, matched_terms[:6]

    best_niche = max(scores.items(), key=lambda item: item[1])[0]
    return best_niche, list(dict.fromkeys(matched_terms))[:8]


def _is_excluded_local(local: str) -> bool:
    low = local.strip().lower()
    if not low or low in _EXCLUDED_EMAIL_LOCAL:
        return True
    return any(low.startswith(prefix) for prefix in _EXCLUDED_EMAIL_PREFIXES)


def _extract_domain_emails(raw_texts: list[str], domain: str) -> list[str]:
    pattern = re.compile(
        rf"\b([a-zA-Z0-9._%+-]+@(?:[a-zA-Z0-9-]+\.)?{re.escape(domain)})\b",
        flags=re.I,
    )
    candidates: list[str] = []
    seen: set[str] = set()
    for blob in raw_texts:
        for match in pattern.findall(blob):
            addr = match.strip().lower()
            if addr in seen:
                continue
            seen.add(addr)
            local = addr.split("@", 1)[0]
            if _is_excluded_local(local):
                continue
            candidates.append(addr)

    def _rank(addr: str) -> tuple[int, str]:
        local = addr.split("@", 1)[0]
        if "." in local and local not in _GENERIC_ROLE_LOCAL:
            return (0, addr)  # Named person (firstname.lastname@)
        if local in _SALES_ROLE_LOCAL:
            return (1, addr)
        if local not in _GENERIC_ROLE_LOCAL and len(local) >= 3:
            return (2, addr)
        return (3, addr)  # Generic fallback (info@, contact@, etc.)

    return sorted(candidates, key=_rank)[:5]


def _extract_leadership_contacts(text: str) -> list[dict[str, Any]]:
    titles_rx = "|".join(re.escape(t) for t in _LEADERSHIP_TITLES)
    name_rx = r"([A-Z][a-z]{1,20}\s+[A-Z][a-zA-Z'-]{1,24}(?:\s+[A-Z][a-zA-Z'-]{1,20})?)"
    patterns = (
        re.compile(rf"{name_rx}\s*[,\-–|:]\s*({titles_rx})\b"),
        re.compile(rf"\b({titles_rx})\s*[,\-–|:]\s*{name_rx}"),
    )
    contacts: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for idx, pat in enumerate(patterns):
        for match in pat.findall(text):
            if idx == 0:
                full_name, title = match[0].strip(), match[1].strip()
            else:
                title, full_name = match[0].strip(), match[1].strip()
            lower_name = full_name.lower()
            if lower_name in seen_names or len(full_name) < 5:
                continue
            if any(bad in lower_name for bad in ("our ", "the ", "privacy", "contact", "staffing")):
                continue
            seen_names.add(lower_name)
            contacts.append(
                {
                    "full_name": full_name,
                    "title": title,
                    "email": None,
                    "email_confidence": "unknown",
                    "is_primary": False,
                }
            )
            if len(contacts) >= 5:
                return contacts
    return contacts


def _build_summary(
    company_name: str,
    meta_desc: str | None,
    text: str,
    niche: str,
    hiring_terms: list[str],
) -> str:
    if meta_desc:
        return meta_desc[:450]
    sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+", text[:2000])
        if 40 <= len(s.strip()) <= 240
    ]
    if sentences:
        return " ".join(sentences[:2])[:450]
    focus = ", ".join(hiring_terms[:4]) if hiring_terms else niche.replace("_", "/")
    return f"{company_name} is a recruiting and staffing partner focused on {focus} talent."


def _score_company(
    *,
    is_staffing: bool,
    niche: str,
    country: str,
    has_decision_maker_or_email: bool,
) -> tuple[int, str]:
    score = 0
    if is_staffing:
        score += 35
    if niche in {"it_tech", "engineering", "healthcare", "finance", "federal"}:
        score += 25
    if country in {"US", "UK", "IN"}:
        score += 20
    if has_decision_maker_or_email:
        score += 20
    tier = "tier_1" if score >= 70 else ("tier_2" if score >= 40 else "skip")
    return score, tier


def research_company(
    company: dict[str, Any],
    client: httpx.Client | None = None,
    *,
    _claimed: bool = False,
) -> dict[str, Any]:
    company_id = int(company["id"])
    domain = str(company["domain"])
    base_url = str(company["website_url"])

    if not _claimed:
        with _INFLIGHT_LOCK:
            if company_id in _INFLIGHT_COMPANY_IDS:
                logger.info(
                    "sdr.research company_id=%s domain=%s status=skipped_inflight",
                    company_id,
                    domain,
                )
                return {
                    "company": company,
                    "contacts": sdr_repository.list_contacts_for_company(company_id),
                    "pages_fetched": 0,
                    "note": "Already researching in flight.",
                }
            _INFLIGHT_COMPANY_IDS.add(company_id)

    started = time.perf_counter()
    own_client = client is None
    if own_client:
        client = httpx.Client(
            timeout=_HTTP_TIMEOUT,
            headers={"User-Agent": _BOT_USER_AGENT},
            follow_redirects=True,
            verify=True,
        )

    raw_pages_count = 0
    text_pages: list[str] = []
    mailto_candidates: list[str] = []
    meta_desc: str | None = None
    fetch_note: str | None = None

    try:
        try:
            resp = client.get(base_url)
            if resp.status_code < 400 and resp.text:
                raw_pages_count += 1
                home_text, meta_desc, home_links, home_mailtos = _parse_html_page(
                    resp.text[:_MAX_HTML_CHARS]
                )
                text_pages.append(home_text)
                mailto_candidates.extend(home_mailtos)
                for sub_url in _pick_internal_urls(base_url, domain, home_links):
                    try:
                        sub_resp = client.get(sub_url)
                        if sub_resp.status_code < 400 and sub_resp.text:
                            raw_pages_count += 1
                            sub_text, _, _, sub_mailtos = _parse_html_page(
                                sub_resp.text[:_MAX_HTML_CHARS]
                            )
                            text_pages.append(sub_text)
                            mailto_candidates.extend(sub_mailtos)
                    except Exception:
                        continue
            else:
                fetch_note = f"Public site returned HTTP {resp.status_code}."
        except Exception as exc:
            fetch_note = f"Public site unreachable ({type(exc).__name__})."
        finally:
            if own_client and client is not None:
                client.close()

        # Remove any stale internal/non-sales mailboxes from earlier runs.
        sdr_repository.purge_excluded_contacts(company_id, _EXCLUDED_EMAIL_LOCAL)

        combined_text = " ".join(text_pages)
        low_text = combined_text.lower()
        is_staffing = any(kw in low_text for kw in _STAFFING_KEYWORDS) or any(
            hint in str(company.get("name") or "").lower()
            for hint in ("staffing", "recruit", "talent", "systems", "workforce", "global", "healthcare")
        )
        country = _detect_country(domain, combined_text, str(company.get("country") or "OTHER"))
        niche, niche_terms = _detect_niche(combined_text, str(company.get("niche") or "general"))

        emails = (
            _extract_domain_emails([*text_pages, " ".join(mailto_candidates)], domain)
            if raw_pages_count
            else []
        )
        leaders = _extract_leadership_contacts(combined_text[:120_000]) if combined_text else []

        existing_contacts = sdr_repository.list_contacts_for_company(company_id)
        extracted_contacts: list[dict[str, Any]] = []
        for idx, email in enumerate(emails):
            local = email.split("@", 1)[0]
            pretty_local = local.replace(".", " ").replace("_", " ").title()
            matched_leader = leaders[idx] if idx < len(leaders) else None
            is_named = "." in local and local not in _GENERIC_ROLE_LOCAL
            extracted_contacts.append(
                {
                    "full_name": matched_leader["full_name"]
                    if matched_leader
                    else (pretty_local if is_named else f"{company['name']} Partnerships"),
                    "title": matched_leader["title"]
                    if matched_leader
                    else ("Partnerships / Sales" if idx == 0 else None),
                    "email": email,
                    "email_confidence": "verified_public",
                    "is_primary": idx == 0,
                }
            )
        for leader in leaders[len(emails) :]:
            extracted_contacts.append(leader)

        if not emails and extracted_contacts and not any(c.get("email") for c in existing_contacts):
            extracted_contacts[0]["is_primary"] = True

        if extracted_contacts:
            contacts = sdr_repository.replace_or_upsert_contacts_for_company(
                company_id, extracted_contacts
            )
        else:
            contacts = existing_contacts

        has_contact_signal = any(
            bool(c.get("email")) or bool(c.get("title")) for c in contacts
        )
        fit_score, icp_tier = _score_company(
            is_staffing=is_staffing,
            niche=niche,
            country=country,
            has_decision_maker_or_email=has_contact_signal,
        )

        hiring_focus = ", ".join(niche_terms) if niche_terms else niche.replace("_", " ")
        if combined_text:
            summary = _build_summary(company["name"], meta_desc, combined_text, niche, niche_terms)
        else:
            summary = company.get("summary") or (
                f"{company['name']} ({domain}) — {fetch_note or 'queued for manual review.'}"
            )

        updated = sdr_repository.update_company_research(
            company_id,
            country=country,
            niche=niche,
            summary=summary,
            hiring_focus=hiring_focus,
            fit_score=fit_score,
            icp_tier=icp_tier,
            status="researched",
        )
        final_company = updated or company
        duration_ms = (time.perf_counter() - started) * 1000
        logger.info(
            "sdr.research company_id=%s domain=%s pages=%s contacts=%s score=%s tier=%s status=%s duration_ms=%.1f",
            company_id,
            domain,
            raw_pages_count,
            len(contacts),
            final_company.get("fit_score"),
            final_company.get("icp_tier"),
            final_company.get("status"),
            duration_ms,
        )
        return {
            "company": final_company,
            "contacts": contacts,
            "pages_fetched": raw_pages_count,
            "note": fetch_note,
        }
    finally:
        if not _claimed:
            with _INFLIGHT_LOCK:
                _INFLIGHT_COMPANY_IDS.discard(company_id)


def run_research_batch(
    *, company_ids: list[int] | None = None, limit: int = 6
) -> dict[str, Any]:
    started = time.perf_counter()
    targets = sdr_repository.list_companies_for_research(
        company_ids=company_ids, limit=limit
    )

    claimed: list[dict[str, Any]] = []
    skipped_inflight: list[int] = []
    with _INFLIGHT_LOCK:
        for company in targets:
            cid = int(company["id"])
            if cid in _INFLIGHT_COMPANY_IDS:
                skipped_inflight.append(cid)
                continue
            _INFLIGHT_COMPANY_IDS.add(cid)
            claimed.append(company)

    results: list[dict[str, Any]] = []
    try:
        if len(claimed) == 1:
            results = [research_company(claimed[0], _claimed=True)]
        elif len(claimed) > 1:
            workers = min(_RESEARCH_MAX_WORKERS, len(claimed))
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
                results = list(
                    executor.map(
                        lambda c: research_company(c, _claimed=True),
                        claimed,
                    )
                )
    finally:
        if claimed:
            claimed_ids = {int(c["id"]) for c in claimed}
            with _INFLIGHT_LOCK:
                _INFLIGHT_COMPANY_IDS.difference_update(claimed_ids)

    duration_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "sdr.research_batch requested=%s executed=%s skipped_inflight=%s duration_ms=%.1f",
        len(targets),
        len(results),
        len(skipped_inflight),
        duration_ms,
    )
    return {
        "researched": len(results),
        "skipped_inflight": len(skipped_inflight),
        "items": [r["company"] for r in results],
    }
