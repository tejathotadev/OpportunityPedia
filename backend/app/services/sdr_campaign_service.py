"""Gemini AI pitch drafting and safe approved outbound sender for AI SDR."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

from fastapi import HTTPException, status

from app.core.config import settings
from app.repositories import sdr_repository
from app.services import email_service, gemini_service

logger = logging.getLogger("opportunitypedia.sdr")

_OPT_OUT_LINE = 'Reply "unsubscribe" to opt out of future emails from OpportunityPedia.'
_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
_NICHE_LABELS = {
    "it_tech": "IT & technology",
    "healthcare": "healthcare",
    "finance": "finance & accounting",
    "engineering": "engineering & manufacturing",
    "federal": "federal & cleared",
    "general": "specialty",
}
_COUNTRY_LABELS = {
    "US": "US",
    "UK": "UK",
    "IN": "India",
    "OTHER": "your region",
}


def _word_count_trim(body: str, max_words: int = 135) -> str:
    words = body.split()
    if len(words) <= max_words:
        return body.strip()
    paragraphs = [p.strip() for p in body.split("\n\n") if p.strip()]
    kept: list[str] = []
    running = 0
    for para in paragraphs:
        cnt = len(para.split())
        if running + cnt <= max_words or not kept:
            kept.append(para)
            running += cnt
        else:
            break
    return "\n\n".join(kept).strip()


def _fallback_draft(
    *,
    company: dict[str, Any],
    contact: dict[str, Any],
    step_number: int = 1,
    value_prop_angle: str = "live_hiring_signals",
) -> dict[str, str]:
    agency = str(company["name"]).strip()
    niche_label = _NICHE_LABELS.get(str(company.get("niche") or "general"), "specialty")
    region_label = _COUNTRY_LABELS.get(str(company.get("country") or "OTHER"), "your region")
    first_name = str(contact.get("full_name") or "").split()[0] if contact.get("full_name") else ""
    greeting = f"Hi {first_name}," if first_name and first_name.lower() not in {agency.lower(), "team"} else f"Hi {agency} team,"

    if step_number == 2:
        subject = f"Quick follow-up: {niche_label} hiring surges in {region_label}"
        body = (
            f"{greeting}\n\n"
            f"Following up on my earlier note for {agency}. We track live employer hiring surges and "
            f"new federal staffing awards before roles saturate job boards.\n\n"
            f"Happy to send over 5 sample {niche_label} accounts hiring right now in {region_label} "
            f"so your recruiting team can review the fit.\n\n"
            f"Worth sending those over?\n\n"
            f"Best,\nOpportunityPedia Team"
        )
        return {"subject": subject[:120], "body": body}

    subject = f"Live {niche_label} client hiring signals for {agency}"
    body = (
        f"{greeting}\n\n"
        f"I noticed {agency}'s focus on {niche_label} recruiting across {region_label}. "
        f"OpportunityPedia helps staffing teams spot live employer hiring surges and federal staffing "
        f"opportunities earlier than job boards, so your recruiters reach hiring managers before "
        f"requisitions go wide.\n\n"
        f"Would you be open to a quick 10-minute walkthrough or a few sample live leads in "
        f"{niche_label}?\n\n"
        f"Best,\nOpportunityPedia Team"
    )
    return {"subject": subject[:120], "body": body}


def _build_gemini_prompt(
    *,
    company: dict[str, Any],
    contact: dict[str, Any],
    step_number: int,
    value_prop_angle: str,
) -> str:
    niche_label = _NICHE_LABELS.get(str(company.get("niche") or "general"), "specialty")
    region_label = _COUNTRY_LABELS.get(str(company.get("country") or "OTHER"), "your market")
    recipient_name = str(contact.get("full_name") or "").strip()
    recipient_title = str(contact.get("title") or "").strip()
    focus = str(company.get("hiring_focus") or niche_label).strip()
    summary = str(company.get("summary") or "").strip()[:300]

    return f"""Write a short, personalized B2B outbound email from OpportunityPedia to a staffing/recruiting agency.

Return ONLY valid JSON with keys "subject" and "body". No markdown or code fences.

Strict rules:
- Body MUST be under 135 words, plain text, natural and peer-level.
- Zero spam buzzwords ("guaranteed", "act now", "10x", "revolutionize"), zero emojis, zero exclamation marks.
- Reference the agency's name, their {niche_label} staffing focus, and {region_label}.
- Explain how OpportunityPedia detects live employer hiring surges and federal staffing opportunities earlier than job boards so their recruiters win exclusive client requisitions faster.
- End with a low-friction CTA (either a 10-minute walkthrough or sending sample live leads in their niche).
- Do NOT include an unsubscribe line (the sender adds it automatically).
- Step number: {step_number} ({'initial outreach' if step_number == 1 else 'brief polite follow-up'}).
- Angle: {value_prop_angle}.

TARGET CONTEXT:
Agency Name: {company.get('name')}
Website: {company.get('domain')}
Region: {region_label}
Niche: {niche_label}
Hiring Focus: {focus}
Company Summary: {summary}
Recipient Name: {recipient_name}
Recipient Title: {recipient_title}
"""


def _draft_with_ai_or_fallback(
    *,
    company: dict[str, Any],
    contact: dict[str, Any],
    step_number: int,
    value_prop_angle: str,
) -> tuple[dict[str, str], str]:
    if not (settings.GEMINI_API_KEY or "").strip():
        return (
            _fallback_draft(
                company=company,
                contact=contact,
                step_number=step_number,
                value_prop_angle=value_prop_angle,
            ),
            "template_fallback",
        )
    try:
        raw = gemini_service._call_gemini(
            prompt=_build_gemini_prompt(
                company=company,
                contact=contact,
                step_number=step_number,
                value_prop_angle=value_prop_angle,
            ),
            temperature=0.35,
            json_mode=True,
        )
        parsed = gemini_service._parse_draft_json(raw)
        return (
            {
                "subject": parsed["subject"][:160],
                "body": _word_count_trim(parsed["body"], max_words=138),
            },
            "gemini",
        )
    except Exception as exc:
        logger.warning(
            "Gemini draft fallback for company_id=%s: %s",
            company.get("id"),
            exc,
        )
        return (
            _fallback_draft(
                company=company,
                contact=contact,
                step_number=step_number,
                value_prop_angle=value_prop_angle,
            ),
            "template_fallback",
        )


def generate_drafts_for_companies(
    *,
    company_ids: list[int] | None = None,
    limit: int = 10,
    campaign_id: int | None = None,
    step_number: int = 1,
    actor_id: int | None = None,
) -> dict[str, Any]:
    campaign = (
        {"id": campaign_id, "value_prop_angle": "live_hiring_signals"}
        if campaign_id is not None
        else sdr_repository.get_or_create_default_campaign(created_by=actor_id)
    )
    resolved_campaign_id = int(campaign["id"])
    angle = str(campaign.get("value_prop_angle") or "live_hiring_signals")

    targets = sdr_repository.list_companies_for_drafting(
        company_ids=company_ids, limit=limit
    )

    generated: list[dict[str, Any]] = []
    skipped_no_email: list[int] = []
    skipped_suppressed: list[int] = []
    skipped_existing: list[int] = []
    sources_used: dict[str, int] = {"gemini": 0, "template_fallback": 0}

    for company in targets:
        cid = int(company["id"])
        suppressed, _reason = sdr_repository.is_suppressed(domain=company["domain"])
        if suppressed:
            sdr_repository.set_company_status(cid, "suppressed")
            skipped_suppressed.append(cid)
            continue

        if sdr_repository.has_existing_queue_item(
            company_id=cid, step_number=step_number
        ):
            skipped_existing.append(cid)
            continue

        contacts = sdr_repository.list_contacts_for_company(cid)
        chosen: dict[str, Any] | None = None
        for contact in contacts:
            email = str(contact.get("email") or "").strip().lower()
            if not email or not _EMAIL_RE.fullmatch(email):
                continue
            email_suppressed, _ = sdr_repository.is_suppressed(
                email=email, domain=company["domain"]
            )
            if email_suppressed:
                continue
            chosen = contact
            break

        if not chosen:
            skipped_no_email.append(cid)
            continue

        draft_started = time.perf_counter()
        draft, mode = _draft_with_ai_or_fallback(
            company=company,
            contact=chosen,
            step_number=step_number,
            value_prop_angle=angle,
        )
        sources_used[mode] = sources_used.get(mode, 0) + 1

        queued = sdr_repository.enqueue_draft(
            campaign_id=resolved_campaign_id,
            company_id=cid,
            contact_id=int(chosen["id"]),
            recipient_email=str(chosen["email"]),
            recipient_name=chosen.get("full_name"),
            step_number=step_number,
            subject=draft["subject"],
            body=draft["body"],
        )
        if str(company.get("status") or "") in {"discovered", "researched"}:
            sdr_repository.set_company_status(cid, "queued")

        logger.info(
            "sdr.draft company_id=%s domain=%s mode=%s step=%s status=pending_review duration_ms=%.1f",
            cid,
            company.get("domain"),
            mode,
            step_number,
            (time.perf_counter() - draft_started) * 1000,
        )
        generated.append(sdr_repository.get_queue_item(int(queued["id"])) or queued)

    return {
        "generated": len(generated),
        "skipped_no_email": skipped_no_email,
        "skipped_suppressed": skipped_suppressed,
        "skipped_existing": skipped_existing,
        "generation_modes": sources_used,
        "items": generated,
    }


def update_queue_item(
    item_id: int,
    *,
    subject: str | None = None,
    body: str | None = None,
    recipient_email: str | None = None,
    approval_status: str | None = None,
    admin_id: int,
) -> dict[str, Any]:
    existing = sdr_repository.get_queue_item(item_id)
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Queue item not found"
        )
    if existing["approval_status"] == "sent":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sent outreach items cannot be edited",
        )

    target_email = (
        recipient_email.strip().lower()
        if recipient_email is not None
        else existing["recipient_email"]
    )
    if recipient_email is not None and not _EMAIL_RE.fullmatch(target_email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid recipient_email",
        )

    next_status = (
        approval_status.strip().lower()
        if approval_status is not None
        else None
    )
    if next_status is not None and next_status not in {
        "pending_review",
        "approved",
        "rejected",
    }:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="approval_status must be pending_review, approved, or rejected",
        )

    if next_status == "approved" or recipient_email is not None:
        suppressed, reason = sdr_repository.is_suppressed(
            email=target_email,
            domain=existing.get("company_domain"),
        )
        if suppressed and next_status != "rejected":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Recipient is suppressed ({reason})",
            )

    if subject is not None or body is not None or recipient_email is not None:
        sdr_repository.update_draft_content(
            item_id,
            subject=subject,
            body=body,
            recipient_email=target_email if recipient_email is not None else None,
        )

    if next_status is not None:
        sdr_repository.set_approval_status(
            item_id,
            approval_status=next_status,
            reviewed_by=admin_id,
        )

    updated = sdr_repository.get_queue_item(item_id)
    assert updated is not None
    logger.info(
        "sdr.queue item_id=%s company_id=%s approval_status=%s",
        updated["id"],
        updated["company_id"],
        updated["approval_status"],
    )
    return updated


def send_approved_batch(*, limit: int = 25) -> dict[str, Any]:
    campaign = sdr_repository.get_or_create_default_campaign()
    daily_limit = int(campaign.get("daily_send_limit") or 25)
    sent_today = sdr_repository.count_sent_today()
    remaining = max(0, daily_limit - sent_today)

    if remaining <= 0:
        return {
            "sent": 0,
            "failed": 0,
            "skipped_suppressed": 0,
            "daily_limit": daily_limit,
            "sent_today": sent_today,
            "remaining_today": 0,
            "daily_limit_reached": True,
            "items": [],
        }

    batch_limit = min(max(1, int(limit)), remaining)
    ready = sdr_repository.list_approved_ready_to_send(limit=batch_limit)
    if not ready:
        return {
            "sent": 0,
            "failed": 0,
            "skipped_suppressed": 0,
            "daily_limit": daily_limit,
            "sent_today": sent_today,
            "remaining_today": remaining,
            "daily_limit_reached": False,
            "items": [],
        }

    if not email_service.email_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Platform email delivery is not configured (set RESEND_API_KEY or SMTP_*).",
        )

    batch_started = time.perf_counter()
    sent_count = 0
    failed_count = 0
    suppressed_count = 0
    processed: list[dict[str, Any]] = []

    for item in ready:
        item_started = time.perf_counter()
        item_id = int(item["id"])
        to_email = str(item["recipient_email"]).strip().lower()
        suppressed, reason = sdr_repository.is_suppressed(
            email=to_email,
            domain=item.get("company_domain"),
        )
        if suppressed:
            sdr_repository.set_approval_status(item_id, approval_status="rejected")
            sdr_repository.mark_queue_failed(item_id, f"Suppressed before send ({reason})")
            suppressed_count += 1
            logger.info(
                "sdr.send item_id=%s company_id=%s domain=%s status=suppressed duration_ms=%.1f",
                item_id,
                item.get("company_id"),
                item.get("company_domain"),
                (time.perf_counter() - item_started) * 1000,
            )
            continue

        body_text = str(item["body"]).strip()
        if _OPT_OUT_LINE.lower() not in body_text.lower():
            body_text = f"{body_text}\n\n--\n{_OPT_OUT_LINE}"

        try:
            email_service.send_outreach_email(
                to_email=to_email,
                subject=str(item["subject"]),
                body=body_text,
                reply_to=settings.EMAIL_FROM or settings.SMTP_FROM or settings.SMTP_USER or None,
                from_display_name="OpportunityPedia",
            )
            marked = sdr_repository.mark_queue_sent(item_id)
            sent_count += 1
            logger.info(
                "sdr.send item_id=%s company_id=%s domain=%s status=sent duration_ms=%.1f",
                item_id,
                item.get("company_id"),
                item.get("company_domain"),
                (time.perf_counter() - item_started) * 1000,
            )
            if marked:
                processed.append(marked)
        except Exception as exc:
            marked = sdr_repository.mark_queue_failed(item_id, str(exc)[:350])
            failed_count += 1
            logger.warning(
                "sdr.send item_id=%s company_id=%s domain=%s status=failed duration_ms=%.1f",
                item_id,
                item.get("company_id"),
                item.get("company_domain"),
                (time.perf_counter() - item_started) * 1000,
            )
            if marked:
                processed.append(marked)

    new_sent_today = sdr_repository.count_sent_today()
    logger.info(
        "sdr.send_batch sent=%s failed=%s skipped_suppressed=%s sent_today=%s duration_ms=%.1f",
        sent_count,
        failed_count,
        suppressed_count,
        new_sent_today,
        (time.perf_counter() - batch_started) * 1000,
    )
    return {
        "sent": sent_count,
        "failed": failed_count,
        "skipped_suppressed": suppressed_count,
        "daily_limit": daily_limit,
        "sent_today": new_sent_today,
        "remaining_today": max(0, daily_limit - new_sent_today),
        "daily_limit_reached": new_sent_today >= daily_limit,
        "items": processed,
    }
