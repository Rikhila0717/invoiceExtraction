"""
Shared fixtures for the test suite.

All LLM calls are mocked by default — tests run fast, offline, and free.
Integration tests that hit the real API are marked @pytest.mark.integration.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.excel_loader import VendorContractData
from src.models import (
    Decision,
    DecisionStatus,
    ExtractedInvoice,
    LineItem,
    RateComparison,
    VendorMatch,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SAMPLE_EXCEL = Path(__file__).resolve().parent.parent / "data" / "vendor_contracts.xlsx"


# ── Sample extracted invoices ────────────────────────────────────────────

@pytest.fixture
def clean_invoice() -> ExtractedInvoice:
    """Invoice 1: clean Acme Supplies, all items matchable."""
    return ExtractedInvoice(
        vendor_name="Acme Supplies Inc.",
        vendor_address="123 Market Street, San Francisco, CA",
        invoice_number="INV-1001",
        invoice_date="2025-11-02",
        payment_terms="Net 30",
        line_items=[
            LineItem(description="A4 Paper Box", quantity=20, unit_price=25.00, line_total=500.00, unit_type="box"),
            LineItem(description="Printer Toner Model X", quantity=5, unit_price=120.00, line_total=600.00, unit_type="unit"),
            LineItem(description="Staples Pack", quantity=10, unit_price=8.00, line_total=80.00, unit_type="pack"),
        ],
        subtotal=1180.00,
        tax=97.35,
        shipping=25.00,
        total=1302.35,
        extraction_confidence=0.98,
        uncertainties=[],
    )


@pytest.fixture
def messy_invoice() -> ExtractedInvoice:
    """Invoice 2: OCR-scanned BrightOffice with name/item variations."""
    return ExtractedInvoice(
        vendor_name="Bright Office LLC",
        vendor_address="45 Industrial Rd Suite 200 Austin TX",
        invoice_number="BO-8872",
        invoice_date="2025-11-15",
        line_items=[
            LineItem(description="Standing Desk Rental - Nov", quantity=1, unit_price=150.00, line_total=150.00, unit_type="month"),
            LineItem(description="Ergonomic Chair Rental-Nov", quantity=2, unit_price=90.00, line_total=180.00, unit_type="month"),
            LineItem(description="Cable Mgmt Kit", quantity=3, unit_price=22.50, line_total=67.50, unit_type="unit"),
        ],
        subtotal=397.50,
        tax=32.81,
        shipping=0.00,
        total=430.31,
        notes="Some line items may include bundled services. Totals may include adjustments.",
        extraction_confidence=0.82,
        uncertainties=["OCR scan — some characters may be misread", "Note mentions possible bundled services/adjustments"],
    )


@pytest.fixture
def edge_case_invoice() -> ExtractedInvoice:
    """Invoice 3: Zenith Catering — vendor NOT in approved list."""
    return ExtractedInvoice(
        vendor_name="Zenith Catering Group",
        vendor_address="Los Angeles, CA",
        invoice_number="ZCG-5541",
        invoice_date="2025-10-28",
        line_items=[
            LineItem(description="Corporate Lunch Buffet (45 ppl)", quantity=45, unit_price=18.00, line_total=810.00),
            LineItem(description="Beverage Package", quantity=45, unit_price=5.00, line_total=225.00),
            LineItem(description="Vegetarian Add-on", quantity=12, unit_price=4.50, line_total=54.00),
        ],
        subtotal=1089.00,
        tax=0.00,
        shipping=60.00,
        total=1149.00,
        extraction_confidence=0.95,
        uncertainties=["Tax is $0.00 on a $1089.00 subtotal — may be tax-exempt or an error"],
    )


# ── Vendor contract data ────────────────────────────────────────────────

@pytest.fixture
def contract_data() -> VendorContractData:
    """Load the real Excel file created by create_sample_data.py."""
    if not SAMPLE_EXCEL.exists():
        pytest.skip("vendor_contracts.xlsx not found — run create_sample_data.py first")
    return VendorContractData(SAMPLE_EXCEL)


# ── Vendor match fixtures ────────────────────────────────────────────────

@pytest.fixture
def approved_vendor_match() -> VendorMatch:
    return VendorMatch(
        matched=True,
        matched_vendor_name="Acme Supplies Inc.",
        confidence=1.0,
        aliases_checked=["Acme Supplies Inc.", "Acme Supplies", "ACME"],
        notes=["Exact match on 'Acme Supplies Inc.'"],
    )


@pytest.fixture
def fuzzy_vendor_match() -> VendorMatch:
    return VendorMatch(
        matched=True,
        matched_vendor_name="BrightOffice LLC",
        confidence=0.90,
        aliases_checked=["BrightOffice LLC", "Bright Office LLC"],
        notes=["Fuzzy matched 'Bright Office LLC' → 'BrightOffice LLC' (score 0.90)"],
    )


@pytest.fixture
def unknown_vendor_match() -> VendorMatch:
    return VendorMatch(
        matched=False,
        matched_vendor_name=None,
        confidence=0.30,
        aliases_checked=["Acme Supplies Inc.", "BrightOffice LLC", "Harbor Hardware", "Orbit Software Ltd."],
        notes=["No approved vendor matched 'Zenith Catering Group'."],
    )
