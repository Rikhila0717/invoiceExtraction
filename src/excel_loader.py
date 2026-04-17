"""
Loads the vendor-contracts Excel workbook (the single source of truth)
and exposes three clean data structures:

  • approved_vendors  – list[dict] with name + aliases
  • contracted_rates  – dict keyed by (normalised_vendor, normalised_item)
  • policies          – dict[str, Any] of configurable thresholds

Supports two workbook layouts:
  1. Multi-sheet (structured): "Approved Vendors", "Contracted Rates", "Policies"
  2. Flat + vendor list: one sheet with the extraction data table, and a
     second sheet listing approved vendor names in a single column.
     The loader auto-detects and handles both.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from src.config import (
    DEFAULT_AUTO_APPROVE_MAX_TOTAL,
    DEFAULT_MAX_SHIPPING,
    DEFAULT_TAX_RATE,
    DEFAULT_VARIANCE_THRESHOLD,
    DEFAULT_VENDOR_MATCH_THRESHOLD,
)

logger = logging.getLogger(__name__)


def _norm(text: str) -> str:
    """Lower-case, strip, collapse whitespace — used for fuzzy-key lookup."""
    return " ".join(text.lower().split())


class VendorContractData:
    """Parsed, ready-to-query representation of the Excel file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.approved_vendors: list[dict[str, Any]] = []
        self.contracted_rates: dict[tuple[str, str], dict[str, Any]] = {}
        self.policies: dict[str, Any] = {}
        self._load()

    # ── format detection & dispatch ──────────────────────────────────

    def _load(self) -> None:
        wb = load_workbook(self.path, read_only=True, data_only=True)
        sheet_names_lower = {s.lower(): s for s in wb.sheetnames}

        is_structured = (
            "approved vendors" in sheet_names_lower
            and "contracted rates" in sheet_names_lower
        )

        if is_structured:
            logger.info("Detected multi-sheet (structured) format")
            self._load_vendors_sheet(wb)
            self._load_rates_sheet(wb)
            self._load_policies_sheet(wb)
        else:
            logger.info("Detected flat-table format")
            self._load_flat_with_vendor_list(wb)
            self._apply_default_policies()

        wb.close()

    # ── Multi-sheet loaders (structured format) ──────────────────────

    def _load_vendors_sheet(self, wb) -> None:
        ws = wb["Approved Vendors"]
        rows = list(ws.iter_rows(min_row=2, values_only=True))
        for row in rows:
            if not row or not row[0]:
                continue
            vendor_id, name, aliases_raw, status, email, notes = (
                row + (None,) * (6 - len(row))
            )[:6]
            aliases = (
                [a.strip() for a in str(aliases_raw).split(",")]
                if aliases_raw
                else []
            )
            self.approved_vendors.append(
                {
                    "vendor_id": str(vendor_id).strip(),
                    "vendor_name": str(name).strip(),
                    "aliases": aliases,
                    "status": str(status).strip() if status else "active",
                    "email": str(email).strip() if email else None,
                    "notes": str(notes).strip() if notes else None,
                }
            )

    def _load_rates_sheet(self, wb) -> None:
        ws = wb["Contracted Rates"]
        rows = list(ws.iter_rows(min_row=2, values_only=True))
        for row in rows:
            if not row or not row[0]:
                continue
            vendor, item, sku, unit_type, price, eff, exp = (
                row + (None,) * (7 - len(row))
            )[:7]
            key = (_norm(str(vendor)), _norm(str(item)))
            self.contracted_rates[key] = {
                "vendor_name": str(vendor).strip(),
                "item_description": str(item).strip(),
                "sku": str(sku).strip() if sku else None,
                "unit_type": str(unit_type).strip() if unit_type else None,
                "contracted_unit_price": float(price),
                "effective_date": str(eff) if eff else None,
                "expiry_date": str(exp) if exp else None,
            }

    def _load_policies_sheet(self, wb) -> None:
        if "Policies" not in wb.sheetnames:
            self._apply_default_policies()
            return
        ws = wb["Policies"]
        rows = list(ws.iter_rows(min_row=2, values_only=True))
        raw: dict[str, str] = {}
        for row in rows:
            if not row or not row[0]:
                continue
            raw[str(row[0]).strip()] = str(row[1]).strip() if row[1] else ""

        self.policies = {
            "price_variance_threshold": float(
                raw.get("price_variance_threshold", DEFAULT_VARIANCE_THRESHOLD)
            ),
            "tax_rate": float(raw.get("tax_rate", DEFAULT_TAX_RATE)),
            "max_shipping": float(
                raw.get("max_shipping", DEFAULT_MAX_SHIPPING)
            ),
            "auto_approve_max_total": float(
                raw.get("auto_approve_max_total", DEFAULT_AUTO_APPROVE_MAX_TOTAL)
            ),
            "vendor_match_threshold": float(
                raw.get("vendor_match_threshold", DEFAULT_VENDOR_MATCH_THRESHOLD)
            ),
            "tax_exempt_categories": [
                c.strip()
                for c in raw.get("tax_exempt_categories", "").split(",")
                if c.strip()
            ],
            "shipping_free_threshold": float(
                raw.get("shipping_free_threshold", 1000.0)
            ),
        }

    # ── Flat-table + vendor-list loader ──────────────────────────────

    def _load_flat_with_vendor_list(self, wb) -> None:
        """
        Handle the actual assignment Excel which has:
          • Sheet 1: flat data table (extraction_id, vendor_name,
            invoice_number, invoice_date, line_item_description,
            unit_type, quantity, unit_price, line_total, subtotal,
            tax, shipping, total, currency)
          • Sheet 2: a single-column list of approved vendor names

        Contracted rates are derived from the data table.
        The approved vendor list comes from the dedicated vendor sheet
        (which may include vendors with no line items in the data).
        """
        data_sheet = None
        vendor_list_sheet = None

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            first_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), None)
            if not first_row:
                continue

            headers = [str(c).strip().lower().replace(" ", "_") if c else "" for c in first_row]

            if "extraction_id" in headers or "line_item_description" in headers:
                data_sheet = ws
            elif "vendor_name" in headers and len([h for h in headers if h]) <= 2:
                vendor_list_sheet = ws

        if data_sheet:
            self._parse_data_table(data_sheet)
        if vendor_list_sheet:
            self._parse_vendor_list(vendor_list_sheet)

        logger.info(
            "Loaded %d approved vendors and %d contracted rates",
            len(self.approved_vendors),
            len(self.contracted_rates),
        )

    def _parse_data_table(self, ws) -> None:
        """Extract contracted rates from the flat data table."""
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return

        header = [str(c).strip().lower().replace(" ", "_") if c else "" for c in rows[0]]
        col = {name: i for i, name in enumerate(header) if name}

        def _get(row, key: str) -> Any:
            idx = col.get(key)
            return row[idx] if idx is not None and idx < len(row) else None

        for row in rows[1:]:
            if not row:
                continue
            vendor = _get(row, "vendor_name")
            item = _get(row, "line_item_description")
            unit_price = _get(row, "unit_price")
            unit_type = _get(row, "unit_type")

            if not vendor or not item or unit_price is None:
                continue

            vendor_str = str(vendor).strip()
            item_str = str(item).strip()
            rate_key = (_norm(vendor_str), _norm(item_str))

            # First occurrence per (vendor, item) wins
            if rate_key not in self.contracted_rates:
                self.contracted_rates[rate_key] = {
                    "vendor_name": vendor_str,
                    "item_description": item_str,
                    "sku": None,
                    "unit_type": str(unit_type).strip() if unit_type else None,
                    "contracted_unit_price": float(unit_price),
                    "effective_date": (
                        str(_get(row, "invoice_date"))
                        if _get(row, "invoice_date") else None
                    ),
                    "expiry_date": None,
                }

    def _parse_vendor_list(self, ws) -> None:
        """
        Read the approved vendor list from a single-column sheet.
        Vendors here are the authoritative approved list — some may
        have no line items in the data table (e.g. Zenith Catering).
        """
        seen: set[str] = set()
        rows = list(ws.iter_rows(min_row=2, values_only=True))

        for row in rows:
            if not row or not row[0]:
                continue
            name = str(row[0]).strip()
            if not name or _norm(name) in seen:
                continue
            seen.add(_norm(name))
            self.approved_vendors.append(
                {
                    "vendor_id": "",
                    "vendor_name": name,
                    "aliases": [],
                    "status": "active",
                    "email": None,
                    "notes": None,
                }
            )

    def _apply_default_policies(self) -> None:
        self.policies = {
            "price_variance_threshold": DEFAULT_VARIANCE_THRESHOLD,
            "tax_rate": DEFAULT_TAX_RATE,
            "max_shipping": DEFAULT_MAX_SHIPPING,
            "auto_approve_max_total": DEFAULT_AUTO_APPROVE_MAX_TOTAL,
            "vendor_match_threshold": DEFAULT_VENDOR_MATCH_THRESHOLD,
            "tax_exempt_categories": [],
            "shipping_free_threshold": 1000.0,
        }

    # ── public helpers ───────────────────────────────────────────────

    def get_all_vendor_names_and_aliases(self) -> list[tuple[str, list[str]]]:
        """Return [(canonical_name, [alias, …]), …] for active vendors."""
        return [
            (v["vendor_name"], v["aliases"])
            for v in self.approved_vendors
            if v.get("status", "active").lower() == "active"
        ]

    def get_contracted_price(
        self, vendor_name: str, item_description: str
    ) -> dict[str, Any] | None:
        """Look up a contracted rate by normalised (vendor, item) key."""
        key = (_norm(vendor_name), _norm(item_description))
        return self.contracted_rates.get(key)

    def get_all_items_for_vendor(self, vendor_name: str) -> list[dict[str, Any]]:
        """Return every contracted item for a given vendor."""
        prefix = _norm(vendor_name)
        return [
            v for (vn, _), v in self.contracted_rates.items() if vn == prefix
        ]
