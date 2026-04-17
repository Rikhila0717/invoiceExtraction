"""Tests for Pydantic model validation and serialization."""

import pytest
from pydantic import ValidationError

from src.models import (
    AuditEntry,
    Decision,
    DecisionStatus,
    ExtractedInvoice,
    LineItem,
    ProcessingResult,
    RateComparison,
    VendorMatch,
)


class TestLineItem:
    def test_valid_line_item(self):
        item = LineItem(description="Widget", quantity=10, unit_price=5.0, line_total=50.0)
        assert item.description == "Widget"
        assert item.line_total == 50.0

    def test_optional_unit_type(self):
        item = LineItem(description="Widget", quantity=1, unit_price=1.0, line_total=1.0)
        assert item.unit_type is None

    def test_missing_required_field(self):
        with pytest.raises(ValidationError):
            LineItem(description="Widget", quantity=10, unit_price=5.0)  # missing line_total


class TestExtractedInvoice:
    def test_confidence_bounds(self):
        with pytest.raises(ValidationError):
            ExtractedInvoice(
                vendor_name="X", invoice_number="1", invoice_date="2025-01-01",
                line_items=[], subtotal=0, tax=0, shipping=0, total=0,
                extraction_confidence=1.5,  # out of bounds
            )

    def test_valid_invoice(self, clean_invoice):
        assert clean_invoice.vendor_name == "Acme Supplies Inc."
        assert len(clean_invoice.line_items) == 3

    def test_serialization_roundtrip(self, clean_invoice):
        json_str = clean_invoice.model_dump_json()
        restored = ExtractedInvoice.model_validate_json(json_str)
        assert restored.total == clean_invoice.total


class TestVendorMatch:
    def test_confidence_bounds(self):
        with pytest.raises(ValidationError):
            VendorMatch(matched=True, confidence=-0.1)

    def test_unmatched_vendor(self, unknown_vendor_match):
        assert not unknown_vendor_match.matched
        assert unknown_vendor_match.matched_vendor_name is None


class TestRateComparison:
    def test_no_contracted_price(self):
        rc = RateComparison(
            invoice_item="Mystery Item",
            invoice_unit_price=99.99,
            within_threshold=False,
            notes=["No contracted rate found"],
        )
        assert rc.contracted_unit_price is None
        assert rc.variance_pct is None

    def test_variance_fields(self):
        rc = RateComparison(
            invoice_item="A4 Paper Box",
            invoice_unit_price=25.00,
            contracted_item="A4 Paper Box",
            contracted_unit_price=24.50,
            variance_pct=0.0204,
            within_threshold=True,
        )
        assert rc.within_threshold is True


class TestDecision:
    def test_approved(self):
        d = Decision(
            status=DecisionStatus.APPROVED,
            vendor_match_confidence=1.0,
            variance_detected=False,
            reasoning="All checks passed.",
        )
        assert d.status == DecisionStatus.APPROVED

    def test_flagged_with_questions(self):
        d = Decision(
            status=DecisionStatus.FLAGGED,
            vendor_match_confidence=0.5,
            variance_detected=True,
            flags=["Unknown vendor"],
            clarifying_questions=["Is Zenith an approved vendor?"],
            reasoning="Vendor not found.",
        )
        assert len(d.clarifying_questions) == 1


class TestAuditEntry:
    def test_auto_timestamp(self):
        entry = AuditEntry(step="test", action="testing")
        assert entry.timestamp.endswith("Z") or "+" in entry.timestamp
