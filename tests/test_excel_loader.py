"""Tests for Excel loader — validates that the reference data is parsed correctly."""

import pytest

from src.excel_loader import VendorContractData


class TestVendorLoading:
    def test_loads_all_vendors(self, contract_data: VendorContractData):
        assert len(contract_data.approved_vendors) == 4

    def test_vendor_has_aliases(self, contract_data: VendorContractData):
        acme = next(v for v in contract_data.approved_vendors if "Acme" in v["vendor_name"])
        assert "ACME" in acme["aliases"]
        assert "Acme Supplies" in acme["aliases"]

    def test_vendor_names(self, contract_data: VendorContractData):
        names = {v["vendor_name"] for v in contract_data.approved_vendors}
        assert "Acme Supplies Inc." in names
        assert "BrightOffice LLC" in names
        assert "Harbor Hardware" in names
        assert "Orbit Software Ltd." in names

    def test_vendor_aliases_method(self, contract_data: VendorContractData):
        result = contract_data.get_all_vendor_names_and_aliases()
        assert len(result) == 4
        # Each entry is (canonical, [aliases])
        assert all(isinstance(r, tuple) and len(r) == 2 for r in result)


class TestContractedRates:
    def test_loads_all_rates(self, contract_data: VendorContractData):
        assert len(contract_data.contracted_rates) == 16

    def test_exact_lookup(self, contract_data: VendorContractData):
        rate = contract_data.get_contracted_price("Acme Supplies Inc.", "A4 Paper Box")
        assert rate is not None
        assert rate["contracted_unit_price"] == 24.50

    def test_case_insensitive_lookup(self, contract_data: VendorContractData):
        rate = contract_data.get_contracted_price("ACME SUPPLIES INC.", "a4 paper box")
        assert rate is not None
        assert rate["contracted_unit_price"] == 24.50

    def test_missing_item_returns_none(self, contract_data: VendorContractData):
        rate = contract_data.get_contracted_price("Acme Supplies Inc.", "Unicorn Dust")
        assert rate is None

    def test_get_all_items_for_vendor(self, contract_data: VendorContractData):
        items = contract_data.get_all_items_for_vendor("BrightOffice LLC")
        assert len(items) == 5
        descs = {i["item_description"] for i in items}
        assert "Standing Desk Rental" in descs

    def test_brightoffice_rates(self, contract_data: VendorContractData):
        rate = contract_data.get_contracted_price("BrightOffice LLC", "Standing Desk Rental")
        assert rate is not None
        assert rate["contracted_unit_price"] == 140.00


class TestPolicies:
    def test_variance_threshold(self, contract_data: VendorContractData):
        assert contract_data.policies["price_variance_threshold"] == 0.05

    def test_tax_rate(self, contract_data: VendorContractData):
        assert contract_data.policies["tax_rate"] == 0.0825

    def test_max_shipping(self, contract_data: VendorContractData):
        assert contract_data.policies["max_shipping"] == 30.00

    def test_auto_approve_max(self, contract_data: VendorContractData):
        assert contract_data.policies["auto_approve_max_total"] == 5000.00

    def test_vendor_match_threshold(self, contract_data: VendorContractData):
        assert contract_data.policies["vendor_match_threshold"] == 0.85

    def test_tax_exempt_categories(self, contract_data: VendorContractData):
        cats = contract_data.policies["tax_exempt_categories"]
        assert "rentals" in cats
        assert "subscriptions" in cats
