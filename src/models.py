"""
Pydantic v2 schemas for every data boundary in the pipeline.

Every inter-module contract is a typed model so that:
  • Serialization/deserialization is free (JSON payloads, audit logs).
  • Validation catches bugs at the boundary, not deep inside business logic.
  • The LLM structured-output contract mirrors these models exactly.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


# ── Enums ────────────────────────────────────────────────────────────────

class DecisionStatus(str, Enum):
    APPROVED = "APPROVED"
    FLAGGED = "FLAGGED"
    INVALID = "INVALID"


# ── Invoice Extraction ───────────────────────────────────────────────────

class LineItem(BaseModel):
    """A single line on an invoice."""
    description: str = Field(..., description="Item or service description")
    quantity: float = Field(..., description="Quantity ordered")
    unit_price: float = Field(..., description="Price per unit")
    line_total: float = Field(..., description="Line total (qty × unit_price)")
    unit_type: Optional[str] = Field(None, description="e.g. box, unit, month")


class ExtractedInvoice(BaseModel):
    """Structured representation produced by the extraction step."""
    vendor_name: str
    vendor_address: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    payment_terms: Optional[str] = None
    line_items: list[LineItem]
    subtotal: float
    tax: float
    shipping: float
    total: float
    notes: Optional[str] = None
    extraction_confidence: float = Field(
        ..., ge=0.0, le=1.0,
        description="Self-assessed confidence of extraction quality",
    )
    uncertainties: list[str] = Field(
        default_factory=list,
        description="Specific areas where extraction may be inaccurate",
    )


# ── Vendor Validation ────────────────────────────────────────────────────

class VendorMatch(BaseModel):
    matched: bool
    matched_vendor_name: Optional[str] = None
    confidence: float = Field(..., ge=0.0, le=1.0)
    aliases_checked: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


# ── Rate Comparison ──────────────────────────────────────────────────────

class RateComparison(BaseModel):
    """Comparison of one invoice line item against its contracted rate."""
    invoice_item: str
    invoice_unit_price: float
    contracted_item: Optional[str] = None
    contracted_unit_price: Optional[float] = None
    variance_pct: Optional[float] = Field(
        None, description="(invoice − contracted) / contracted as a ratio",
    )
    within_threshold: bool = True
    match_confidence: float = Field(
        1.0, ge=0.0, le=1.0,
        description="How confident we are that these items match",
    )
    notes: list[str] = Field(default_factory=list)


# ── Decision ─────────────────────────────────────────────────────────────

class Decision(BaseModel):
    """Final verdict on the invoice, with full reasoning."""
    status: DecisionStatus
    vendor_match_confidence: float
    variance_detected: bool
    flags: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)
    reasoning: str


# ── Audit Trail ──────────────────────────────────────────────────────────

class AuditEntry(BaseModel):
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
    )
    step: str
    action: str
    details: dict = Field(default_factory=dict)
    confidence: Optional[float] = None


# ── Complete Result ──────────────────────────────────────────────────────

class ProcessingResult(BaseModel):
    """Top-level container returned by the pipeline for every invoice."""
    invoice_file: str
    extracted_data: ExtractedInvoice
    vendor_match: VendorMatch
    rate_comparisons: list[RateComparison]
    decision: Decision
    audit_trail: list[AuditEntry]
