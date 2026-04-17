"""
Generate the vendor_contracts.xlsx reference file.

Run once:  python create_sample_data.py

The workbook contains three sheets that mirror what a real AP team
would maintain:
  • Approved Vendors  — canonical names + aliases
  • Contracted Rates  — per-SKU unit prices
  • Policies          — variance thresholds, tax/shipping rules

Contracted rates are deliberately set so the three sample invoices
exercise different outcomes:
  Invoice 1 (Acme, clean)       → small variances → APPROVE
  Invoice 2 (BrightOffice, OCR) → rate overages   → FLAG
  Invoice 3 (Zenith, edge-case) → unknown vendor  → FLAG
"""

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

DATA_DIR = Path(__file__).resolve().parent / "data"


def _style_header(ws):
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="4F46E5", end_color="4F46E5", fill_type="solid")
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")


def create_excel():
    wb = Workbook()

    # ── Sheet 1: Approved Vendors ────────────────────────────────────
    ws_v = wb.active
    ws_v.title = "Approved Vendors"
    ws_v.append(["vendor_id", "vendor_name", "aliases", "status", "contact_email", "notes"])
    vendors = [
        ("V001", "Acme Supplies Inc.", "Acme Supplies, ACME, Acme Supply Co.", "active", "accounts@acme.com", "Office supplies vendor"),
        ("V002", "BrightOffice LLC", "Bright Office LLC, BrightOffice, Bright Office", "active", "billing@brightoffice.com", "Office furniture & rentals"),
        ("V003", "Harbor Hardware", "Harbor HW, Harbor Hardware Co.", "active", "invoices@harborhw.com", "Hardware & tools"),
        ("V004", "Orbit Software Ltd.", "Orbit Software, Orbit SW, OrbitSoft", "active", "finance@orbitsw.com", "Software licenses & support"),
    ]
    for v in vendors:
        ws_v.append(v)
    _style_header(ws_v)
    for col in ws_v.columns:
        ws_v.column_dimensions[col[0].column_letter].width = 22

    # ── Sheet 2: Contracted Rates ────────────────────────────────────
    ws_r = wb.create_sheet("Contracted Rates")
    ws_r.append([
        "vendor_name", "item_description", "sku", "unit_type",
        "contracted_unit_price", "effective_date", "expiry_date",
    ])
    rates = [
        # Acme Supplies — prices set close to Invoice 1 values
        ("Acme Supplies Inc.", "A4 Paper Box",          "ACM-001", "box",   24.50,  "2025-01-01", "2026-12-31"),
        ("Acme Supplies Inc.", "Printer Toner Model X", "ACM-002", "unit", 118.00,  "2025-01-01", "2026-12-31"),
        ("Acme Supplies Inc.", "Staples Pack",          "ACM-003", "pack",   8.50,  "2025-01-01", "2026-12-31"),
        ("Acme Supplies Inc.", "Notebooks (Set of 10)", "ACM-004", "set",   45.00,  "2025-01-01", "2026-12-31"),
        ("Acme Supplies Inc.", "Pens (Box)",            "ACM-005", "box",   12.00,  "2025-01-01", "2026-12-31"),
        # BrightOffice — Standing Desk & Chair are priced BELOW invoice (triggers FLAG)
        ("BrightOffice LLC", "Standing Desk Rental",    "BO-001", "month", 140.00,  "2025-01-01", "2026-12-31"),
        ("BrightOffice LLC", "Ergonomic Chair Rental",  "BO-002", "month",  85.00,  "2025-01-01", "2026-12-31"),
        ("BrightOffice LLC", "Cable Management Kit",    "BO-003", "unit",   22.00,  "2025-01-01", "2026-12-31"),
        ("BrightOffice LLC", "Monitor Arm",             "BO-004", "unit",  190.00,  "2025-01-01", "2026-12-31"),
        ("BrightOffice LLC", "Keyboard + Mouse Set",    "BO-005", "unit",  155.00,  "2025-01-01", "2026-12-31"),
        # Harbor Hardware
        ("Harbor Hardware", "Safety Gloves",            "HH-001", "pair",   15.00,  "2025-01-01", "2026-12-31"),
        ("Harbor Hardware", "Ladder Rental",            "HH-002", "day",    45.00,  "2025-01-01", "2026-12-31"),
        ("Harbor Hardware", "Drill Bits Set",           "HH-003", "set",    35.00,  "2025-01-01", "2026-12-31"),
        ("Harbor Hardware", "Fasteners Assortment",     "HH-004", "box",    28.00,  "2025-01-01", "2026-12-31"),
        ("Harbor Hardware", "Tools Rental",             "HH-005", "day",    75.00,  "2025-01-01", "2026-12-31"),
        # Orbit Software
        ("Orbit Software Ltd.", "Priority Support",     "OS-001", "month", 500.00,  "2025-01-01", "2026-12-31"),
    ]
    for r in rates:
        ws_r.append(r)
    _style_header(ws_r)
    for col in ws_r.columns:
        ws_r.column_dimensions[col[0].column_letter].width = 24

    # ── Sheet 3: Policies ────────────────────────────────────────────
    ws_p = wb.create_sheet("Policies")
    ws_p.append(["policy_name", "value", "description"])
    policies = [
        ("price_variance_threshold", "0.05",  "Max allowed price variance (5%) between invoice and contracted rate"),
        ("tax_rate",                 "0.0825", "Standard tax rate (8.25%)"),
        ("max_shipping",             "30.00",  "Maximum shipping charge allowed without flagging"),
        ("auto_approve_max_total",   "5000.00","Maximum invoice total eligible for auto-approval"),
        ("vendor_match_threshold",   "0.85",   "Minimum fuzzy-match score to accept a vendor name"),
        ("tax_exempt_categories",    "rentals,subscriptions", "Item categories that may be tax-exempt"),
        ("shipping_free_threshold",  "1000.00","Subtotal above which shipping should be free or nominal"),
    ]
    for p in policies:
        ws_p.append(p)
    _style_header(ws_p)
    ws_p.column_dimensions["A"].width = 28
    ws_p.column_dimensions["B"].width = 14
    ws_p.column_dimensions["C"].width = 60

    # ── Save ─────────────────────────────────────────────────────────
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out_path = DATA_DIR / "vendor_contracts.xlsx"
    wb.save(out_path)
    print(f"✓ Created {out_path}")


if __name__ == "__main__":
    create_excel()
