"""
End-to-end pipeline tests with mocked LLM calls.

These tests verify the full orchestration logic without requiring
an OpenAI API key — the LLM responses are replaced with deterministic
fixtures, allowing the test suite to run fast and offline.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.excel_loader import VendorContractData
from src.models import DecisionStatus, ExtractedInvoice, ProcessingResult
from src.pipeline import process_invoice


INVOICES_DIR = Path(__file__).resolve().parent.parent / "data" / "invoices"

# ── Mock LLM responses ──────────────────────────────────────────────────

MOCK_CLEAN_EXTRACTION = json.dumps({
    "vendor_name": "Acme Supplies Inc.",
    "vendor_address": "123 Market Street, San Francisco, CA",
    "invoice_number": "INV-1001",
    "invoice_date": "2025-11-02",
    "payment_terms": "Net 30",
    "line_items": [
        {"description": "A4 Paper Box", "quantity": 20, "unit_price": 25.00, "line_total": 500.00, "unit_type": "box"},
        {"description": "Printer Toner Model X", "quantity": 5, "unit_price": 120.00, "line_total": 600.00, "unit_type": "unit"},
        {"description": "Staples Pack", "quantity": 10, "unit_price": 8.00, "line_total": 80.00, "unit_type": "pack"},
    ],
    "subtotal": 1180.00,
    "tax": 97.35,
    "shipping": 25.00,
    "total": 1302.35,
    "notes": None,
    "extraction_confidence": 0.98,
    "uncertainties": [],
})

MOCK_CLEAN_DECISION = json.dumps({
    "status": "APPROVED",
    "vendor_match_confidence": 1.0,
    "variance_detected": False,
    "flags": [],
    "clarifying_questions": [],
    "reasoning": "All line items are within the contracted rate variance threshold. "
                 "Vendor is an exact match. Tax and shipping are within policy limits.",
})

MOCK_MESSY_EXTRACTION = json.dumps({
    "vendor_name": "Bright Office LLC",
    "vendor_address": "45 Industrial Rd Suite 200 Austin TX",
    "invoice_number": "BO-8872",
    "invoice_date": "2025-11-15",
    "payment_terms": None,
    "line_items": [
        {"description": "Standing Desk Rental - Nov", "quantity": 1, "unit_price": 150.00, "line_total": 150.00, "unit_type": "month"},
        {"description": "Ergonomic Chair Rental-Nov", "quantity": 2, "unit_price": 90.00, "line_total": 180.00, "unit_type": "month"},
        {"description": "Cable Mgmt Kit", "quantity": 3, "unit_price": 22.50, "line_total": 67.50, "unit_type": "unit"},
    ],
    "subtotal": 397.50,
    "tax": 32.81,
    "shipping": 0.00,
    "total": 430.31,
    "notes": "Some line items may include bundled services.",
    "extraction_confidence": 0.82,
    "uncertainties": ["OCR scan quality", "Bundled services note"],
})

MOCK_MESSY_DECISION = json.dumps({
    "status": "FLAGGED",
    "vendor_match_confidence": 0.90,
    "variance_detected": True,
    "flags": [
        "Standing Desk Rental exceeds contracted rate by 7.1%",
        "Ergonomic Chair Rental exceeds contracted rate by 5.9%",
    ],
    "clarifying_questions": [
        "Has the Standing Desk Rental rate been renegotiated since the contract was signed?",
        "Does the Ergonomic Chair Rental include any bundled services?",
    ],
    "reasoning": "Two line items exceed the 5% variance threshold.",
})

MOCK_EDGE_EXTRACTION = json.dumps({
    "vendor_name": "Zenith Catering Group",
    "vendor_address": "Los Angeles, CA",
    "invoice_number": "ZCG-5541",
    "invoice_date": "2025-10-28",
    "payment_terms": None,
    "line_items": [
        {"description": "Corporate Lunch Buffet (45 ppl)", "quantity": 45, "unit_price": 18.00, "line_total": 810.00},
        {"description": "Beverage Package", "quantity": 45, "unit_price": 5.00, "line_total": 225.00},
        {"description": "Vegetarian Add-on", "quantity": 12, "unit_price": 4.50, "line_total": 54.00},
    ],
    "subtotal": 1089.00,
    "tax": 0.00,
    "shipping": 60.00,
    "total": 1149.00,
    "notes": None,
    "extraction_confidence": 0.95,
    "uncertainties": ["Tax is $0 — possibly tax-exempt or an error"],
})

MOCK_EDGE_DECISION = json.dumps({
    "status": "FLAGGED",
    "vendor_match_confidence": 0.30,
    "variance_detected": True,
    "flags": [
        "Vendor not in approved list",
        "No contracted rates available",
        "Shipping exceeds maximum",
    ],
    "clarifying_questions": [
        "Is Zenith Catering Group a newly approved vendor?",
        "Was this a one-time event expense requiring separate approval?",
        "Is there a tax exemption certificate on file for this vendor?",
    ],
    "reasoning": "Zenith Catering Group is not found in the approved vendor list.",
})


class _MockOpenAIClient:
    """Mock OpenAI client that accepts any kwargs (including api_key)."""

    def __init__(self, response_json: str):
        self._response_json = response_json

    def __call__(self, **kwargs):
        mock_choice = MagicMock()
        mock_choice.message.content = self._response_json
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        instance = MagicMock()
        instance.chat.completions.create.return_value = mock_response
        return instance


# ── Tests ────────────────────────────────────────────────────────────────

class TestCleanInvoicePipeline:
    @pytest.fixture(autouse=True)
    def _setup(self, contract_data: VendorContractData):
        self.contract_data = contract_data

    @patch("src.decision_engine.OpenAI", new=_MockOpenAIClient(MOCK_CLEAN_DECISION))
    @patch("src.extractor.OpenAI", new=_MockOpenAIClient(MOCK_CLEAN_EXTRACTION))
    def test_clean_invoice_approved(self):
        pdf = INVOICES_DIR / "invoice_clean.pdf"
        if not pdf.exists():
            pytest.skip("Sample PDF not found")

        result = process_invoice(pdf, self.contract_data)

        assert isinstance(result, ProcessingResult)
        assert result.extracted_data.vendor_name == "Acme Supplies Inc."
        assert result.vendor_match.matched is True
        assert result.vendor_match.confidence == 1.0
        assert len(result.rate_comparisons) == 3
        assert len(result.audit_trail) > 0

    @patch("src.decision_engine.OpenAI", new=_MockOpenAIClient(MOCK_CLEAN_DECISION))
    @patch("src.extractor.OpenAI", new=_MockOpenAIClient(MOCK_CLEAN_EXTRACTION))
    def test_audit_trail_has_all_steps(self):
        pdf = INVOICES_DIR / "invoice_clean.pdf"
        if not pdf.exists():
            pytest.skip("Sample PDF not found")

        result = process_invoice(pdf, self.contract_data)
        steps = {e.step for e in result.audit_trail}
        assert "extraction" in steps
        assert "vendor_validation" in steps
        assert "rate_comparison" in steps
        assert "decision" in steps


class TestMessyInvoicePipeline:
    @pytest.fixture(autouse=True)
    def _setup(self, contract_data: VendorContractData):
        self.contract_data = contract_data

    @patch("src.decision_engine.OpenAI", new=_MockOpenAIClient(MOCK_MESSY_DECISION))
    @patch("src.extractor.OpenAI", new=_MockOpenAIClient(MOCK_MESSY_EXTRACTION))
    def test_messy_invoice_flagged(self):
        pdf = INVOICES_DIR / "invoice_messy.pdf"
        if not pdf.exists():
            pytest.skip("Sample PDF not found")

        result = process_invoice(pdf, self.contract_data)

        assert result.decision.status == DecisionStatus.FLAGGED
        assert result.decision.variance_detected is True
        assert len(result.decision.flags) > 0

    @patch("src.decision_engine.OpenAI", new=_MockOpenAIClient(MOCK_MESSY_DECISION))
    @patch("src.extractor.OpenAI", new=_MockOpenAIClient(MOCK_MESSY_EXTRACTION))
    def test_fuzzy_vendor_match(self):
        pdf = INVOICES_DIR / "invoice_messy.pdf"
        if not pdf.exists():
            pytest.skip("Sample PDF not found")

        result = process_invoice(pdf, self.contract_data)
        assert result.vendor_match.matched is True
        assert result.vendor_match.matched_vendor_name == "BrightOffice LLC"


class TestEdgeCasePipeline:
    @pytest.fixture(autouse=True)
    def _setup(self, contract_data: VendorContractData):
        self.contract_data = contract_data

    @patch("src.decision_engine.OpenAI", new=_MockOpenAIClient(MOCK_EDGE_DECISION))
    @patch("src.extractor.OpenAI", new=_MockOpenAIClient(MOCK_EDGE_EXTRACTION))
    def test_edge_case_flagged(self):
        pdf = INVOICES_DIR / "invoice_edge_case.pdf"
        if not pdf.exists():
            pytest.skip("Sample PDF not found")

        result = process_invoice(pdf, self.contract_data)

        assert result.decision.status == DecisionStatus.FLAGGED
        assert result.vendor_match.matched is False
        assert len(result.decision.clarifying_questions) > 0

    @patch("src.decision_engine.OpenAI", new=_MockOpenAIClient(MOCK_EDGE_DECISION))
    @patch("src.extractor.OpenAI", new=_MockOpenAIClient(MOCK_EDGE_EXTRACTION))
    def test_shipping_exceeds_max(self):
        pdf = INVOICES_DIR / "invoice_edge_case.pdf"
        if not pdf.exists():
            pytest.skip("Sample PDF not found")

        result = process_invoice(pdf, self.contract_data)
        shipping_flag = any("shipping" in f.lower() or "Shipping" in f for f in result.decision.flags)
        assert shipping_flag, "Expected a shipping-related flag"
