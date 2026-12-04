"""Pydantic schemas for /me/* responses."""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field


class ProfileResponse(BaseModel):
    flat_no: str
    resident_name: str
    phone: str
    email: str
    is_owner: bool


class ChargeItem(BaseModel):
    charge_year: int
    charge_month: str
    amount: float
    status: str
    paid_date: date | None
    remarks: str | None


class DuesResponse(BaseModel):
    flat_no: str
    total_due: float
    items: list[ChargeItem]


class PaymentsResponse(BaseModel):
    flat_no: str
    items: list[ChargeItem]


class FineItem(BaseModel):
    fine_type: str
    description: str
    amount: float
    fine_date: date
    status: str
    remarks: str | None


class FinesResponse(BaseModel):
    flat_no: str
    total_unpaid_fines: float
    items: list[FineItem]


class MeetingRequestCreate(BaseModel):
    topic: str = Field(min_length=2, max_length=200)
    reason: str = Field(min_length=2, max_length=1000)
    preferred_date: str | None = Field(default=None, max_length=50)
    preferred_time: str | None = Field(default=None, max_length=50)


class MeetingRequestOut(BaseModel):
    id: int
    flat_no: str
    resident_name: str
    topic: str
    reason: str
    preferred_date: str | None
    preferred_time: str | None
    status: str
    scheduled_date: str | None
    scheduled_time: str | None
    duration_minutes: int | None
    rejection_reason: str | None
    calendar_event_id: str | None = None
    meet_link: str | None = None
    calendar_status: str | None = None
    created_at: str
    reviewed_at: str | None
