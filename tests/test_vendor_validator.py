"""Tests for vendor name matching logic."""

import pytest

from src.excel_loader import VendorContractData
from src.vendor_validator import validate_vendor


class TestExactMatch:
    def test_canonical_name(self, contract_data: VendorContractData):
        result = validate_vendor("Acme Supplies Inc.", contract_data)
        assert result.matched is True
        assert result.matched_vendor_name == "Acme Supplies Inc."
        assert result.confidence == 1.0

    def test_alias_match(self, contract_data: VendorContractData):
        result = validate_vendor("ACME", contract_data)
        assert result.matched is True
        assert result.matched_vendor_name == "Acme Supplies Inc."
        assert result.confidence == 1.0

    def test_alias_bright_office(self, contract_data: VendorContractData):
        result = validate_vendor("Bright Office LLC", contract_data)
        assert result.matched is True
        assert result.matched_vendor_name == "BrightOffice LLC"

    def test_case_insensitive(self, contract_data: VendorContractData):
        result = validate_vendor("acme supplies inc.", contract_data)
        assert result.matched is True


class TestFuzzyMatch:
    def test_slight_misspelling(self, contract_data: VendorContractData):
        result = validate_vendor("Acme Suplies Inc", contract_data)
        assert result.matched is True
        assert result.confidence >= 0.85

    def test_brightoffice_no_space(self, contract_data: VendorContractData):
        result = validate_vendor("BrightOffice", contract_data)
        assert result.matched is True
        assert result.matched_vendor_name == "BrightOffice LLC"

    def test_harbor_hw_abbreviation(self, contract_data: VendorContractData):
        result = validate_vendor("Harbor HW", contract_data)
        assert result.matched is True
        assert result.matched_vendor_name == "Harbor Hardware"


class TestNoMatch:
    def test_unknown_vendor(self, contract_data: VendorContractData):
        result = validate_vendor("Zenith Catering Group", contract_data)
        assert result.matched is False
        assert result.matched_vendor_name is None
        assert result.confidence < 0.85

    def test_completely_random(self, contract_data: VendorContractData):
        result = validate_vendor("XYZ Corp Intergalactic", contract_data)
        assert result.matched is False

    def test_empty_string(self, contract_data: VendorContractData):
        result = validate_vendor("", contract_data)
        assert result.matched is False


class TestThresholdOverride:
    def test_lower_threshold_matches_more(self, contract_data: VendorContractData):
        # With default threshold Zenith doesn't match
        strict = validate_vendor("Zenith Catering Group", contract_data, threshold=0.85)
        assert strict.matched is False

        # With very low threshold it might match something
        loose = validate_vendor("Zenith Catering Group", contract_data, threshold=0.10)
        assert loose.matched is True
