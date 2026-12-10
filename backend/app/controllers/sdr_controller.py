"""Admin-only AI SDR Customer Acquisition Engine endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import Body, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import require_admin
from app.repositories import sdr_repository
from app.services import (
    sdr_campaign_service,
    sdr_discovery_service,
    sdr_research_service,
)


class DiscoverImportBody(BaseModel):
    records: list[dict[str, Any]] | None = None
    items: list[dict[str, Any]] | None = None
    csv_text: str | None = Field(default=None, max_length=200000)


class ResearchRunBody(BaseModel):
    company_ids: list[int] | None = None
    limit: int = Field(default=6, ge=1, le=50)


class GenerateDraftsBody(BaseModel):
    company_ids: list[int] | None = None
    limit: int = Field(default=10, ge=1, le=50)
    campaign_id: int | None = None
    step_number: int = Field(default=1, ge=1, le=2)


class UpdateQueueBody(BaseModel):
    subject: str | None = Field(default=None, min_length=2, max_length=240)
    body: str | None = Field(default=None, min_length=5, max_length=8000)
    recipient_email: str | None = Field(default=None, max_length=254)
    approval_status: str | None = Field(default=None, max_length=32)


class SendApprovedBody(BaseModel):
    limit: int = Field(default=25, ge=1, le=100)


class AddSuppressionBody(BaseModel):
    email: str | None = Field(default=None, max_length=254)
    domain: str | None = Field(default=None, max_length=254)
    reason: str = Field(default="manual_block", max_length=32)


def get_overview(_admin: dict = Depends(require_admin)):
    return sdr_repository.get_overview_stats()


def list_companies(
    status_filter: str | None = Query(default=None, alias="status"),
    country: str | None = Query(default=None),
    niche: str | None = Query(default=None),
    icp_tier: str | None = Query(default=None),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _admin: dict = Depends(require_admin),
):
    return sdr_repository.list_companies(
        status=status_filter,
        country=country,
        niche=niche,
        icp_tier=icp_tier,
        q=q,
        page=page,
        page_size=page_size,
    )


def get_company(company_id: int, _admin: dict = Depends(require_admin)):
    company = sdr_repository.get_company(company_id)
    if not company:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="SDR company not found"
        )
    contacts = sdr_repository.list_contacts_for_company(company_id)
    queue = sdr_repository.list_queue(company_id=company_id, page=1, page_size=50)["items"]
    return {"company": company, "contacts": contacts, "queue": queue}


def discover_import(
    body: DiscoverImportBody,
    _admin: dict = Depends(require_admin),
):
    records = body.records if body.records is not None else body.items
    if not records and not (body.csv_text or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide records or csv_text to import",
        )
    return sdr_discovery_service.import_agencies(
        records=records,
        csv_text=body.csv_text,
        source_type="manual_import",
    )


def discover_seed(_admin: dict = Depends(require_admin)):
    return sdr_discovery_service.import_seed_catalog()


def run_research(
    body: ResearchRunBody | None = Body(default=None),
    _admin: dict = Depends(require_admin),
):
    req = body or ResearchRunBody()
    return sdr_research_service.run_research_batch(
        company_ids=req.company_ids,
        limit=req.limit,
    )


def generate_drafts(
    body: GenerateDraftsBody | None = Body(default=None),
    admin: dict = Depends(require_admin),
):
    req = body or GenerateDraftsBody()
    return sdr_campaign_service.generate_drafts_for_companies(
        company_ids=req.company_ids,
        limit=req.limit,
        campaign_id=req.campaign_id,
        step_number=req.step_number,
        actor_id=int(admin["id"]),
    )


def list_queue(
    approval_status: str | None = Query(default=None),
    company_id: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _admin: dict = Depends(require_admin),
):
    return sdr_repository.list_queue(
        approval_status=approval_status,
        company_id=company_id,
        page=page,
        page_size=page_size,
    )


def update_queue_item(
    item_id: int,
    body: UpdateQueueBody,
    admin: dict = Depends(require_admin),
):
    return sdr_campaign_service.update_queue_item(
        item_id,
        subject=body.subject,
        body=body.body,
        recipient_email=body.recipient_email,
        approval_status=body.approval_status,
        admin_id=int(admin["id"]),
    )


def send_approved(
    body: SendApprovedBody | None = Body(default=None),
    _admin: dict = Depends(require_admin),
):
    req = body or SendApprovedBody()
    return sdr_campaign_service.send_approved_batch(limit=req.limit)


def list_suppressions(_admin: dict = Depends(require_admin)):
    return {"items": sdr_repository.list_suppressions()}


def add_suppression(
    body: AddSuppressionBody,
    admin: dict = Depends(require_admin),
):
    email = (body.email or "").strip().lower() or None
    domain = (body.domain or "").strip().lower() or None
    if domain:
        parsed = sdr_discovery_service.normalize_website_and_domain(domain)
        domain = parsed[1] if parsed else domain.lstrip("@")
    if not email and not domain:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="email or domain is required",
        )
    reason = (body.reason or "manual_block").strip().lower()
    if reason not in {"unsubscribed", "bounced", "existing_customer", "manual_block"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="reason must be unsubscribed, bounced, existing_customer, or manual_block",
        )
    return sdr_repository.add_suppression(
        email=email,
        domain=domain,
        reason=reason,
        created_by=int(admin["id"]),
    )


def delete_suppression(suppression_id: int, _admin: dict = Depends(require_admin)):
    if not sdr_repository.remove_suppression(suppression_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Suppression entry not found",
        )
    return {"ok": True, "id": suppression_id}
