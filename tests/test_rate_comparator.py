"""Tests for rate comparison logic."""

import pytest

from src.excel_loader import VendorContractData
from src.models import ExtractedInvoice
from src.rate_comparator import compare_rates


class TestCleanInvoiceRates:
    """Invoice 1: Acme Supplies — all items should match with small variances."""

    def test_all_items_compared(self, clean_invoice: ExtractedInvoice, contract_data: VendorContractData):
        results = compare_rates(clean_invoice, "Acme Supplies Inc.", contract_data)
        assert len(results) == 3

    def test_a4_paper_variance(self, clean_invoice: ExtractedInvoice, contract_data: VendorContractData):
        results = compare_rates(clean_invoice, "Acme Supplies Inc.", contract_data)
        a4 = next(r for r in results if "A4 Paper" in r.invoice_item)
        # $25.00 vs $24.50 → +2.04%
        assert a4.contracted_unit_price == 24.50
        assert a4.variance_pct is not None
        assert abs(a4.variance_pct - 0.0204) < 0.001
        assert a4.within_threshold is True

    def test_toner_variance(self, clean_invoice: ExtractedInvoice, contract_data: VendorContractData):
        results = compare_rates(clean_invoice, "Acme Supplies Inc.", contract_data)
        toner = next(r for r in results if "Toner" in r.invoice_item)
        # $120.00 vs $118.00 → +1.69%
        assert toner.within_threshold is True

    def test_staples_cheaper_still_ok(self, clean_invoice: ExtractedInvoice, contract_data: VendorContractData):
        results = compare_rates(clean_invoice, "Acme Supplies Inc.", contract_data)
        staples = next(r for r in results if "Staples" in r.invoice_item)
        # $8.00 vs $8.50 → -5.88% (cheaper — but within abs 5%? borderline)
        assert staples.variance_pct is not None
        assert staples.variance_pct < 0  # invoice is cheaper


class TestMessyInvoiceRates:
    """Invoice 2: BrightOffice — fuzzy item matching, some overages."""

    def test_standing_desk_exceeds_threshold(self, messy_invoice: ExtractedInvoice, contract_data: VendorContractData):
        results = compare_rates(messy_invoice, "BrightOffice LLC", contract_data)
        desk = next(r for r in results if "Standing Desk" in r.invoice_item)
        # $150.00 vs $140.00 → +7.14%
        assert desk.variance_pct is not None
        assert desk.variance_pct > 0.05
        assert desk.within_threshold is False

    def test_cable_mgmt_fuzzy_match(self, messy_invoice: ExtractedInvoice, contract_data: VendorContractData):
        results = compare_rates(messy_invoice, "BrightOffice LLC", contract_data)
        cable = next(r for r in results if "Cable" in r.invoice_item)
        # "Cable Mgmt Kit" should fuzzy-match "Cable Management Kit"
        assert cable.contracted_item is not None
        assert cable.match_confidence < 1.0  # fuzzy, not exact

    def test_chair_exceeds_threshold(self, messy_invoice: ExtractedInvoice, contract_data: VendorContractData):
        results = compare_rates(messy_invoice, "BrightOffice LLC", contract_data)
        chair = next(r for r in results if "Chair" in r.invoice_item)
        # $90.00 vs $85.00 → +5.88%
        assert chair.within_threshold is False


class TestEdgeCaseNoVendorRates:
    """Invoice 3: Zenith — no contracted items exist."""

    def test_all_items_flagged(self, edge_case_invoice: ExtractedInvoice, contract_data: VendorContractData):
        results = compare_rates(edge_case_invoice, "Zenith Catering Group", contract_data)
        assert len(results) == 3
        assert all(not r.within_threshold for r in results)

    def test_no_contracted_prices(self, edge_case_invoice: ExtractedInvoice, contract_data: VendorContractData):
        results = compare_rates(edge_case_invoice, "Zenith Catering Group", contract_data)
        assert all(r.contracted_unit_price is None for r in results)
