"""
Line-item rate comparison engine.

For each invoice line item:
  1. Try exact normalised match against contracted items.
  2. Fall back to fuzzy matching (handles OCR abbreviations like
     "Cable Mgmt Kit" → "Cable Management Kit").
  3. Compute % variance: (invoice − contracted) / contracted.
  4. Flag items exceeding the allowed threshold.

Items with no contract match are always flagged.
"""

from __future__ import annotations

from thefuzz import fuzz

from src.excel_loader import VendorContractData
from src.models import ExtractedInvoice, LineItem, RateComparison


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _find_best_match(
    item: LineItem,
    vendor_items: list[dict],
) -> tuple[dict | None, float]:
    """Return the best-matching contracted item and its confidence score."""
    norm_desc = _norm(item.description)

    # Pass 1: exact match
    for vi in vendor_items:
        if _norm(vi["item_description"]) == norm_desc:
            return vi, 1.0

    # Pass 2: fuzzy match
    best_score = 0.0
    best_item = None
    for vi in vendor_items:
        score = fuzz.token_sort_ratio(norm_desc, _norm(vi["item_description"]))
        if score > best_score:
            best_score = score
            best_item = vi

    confidence = best_score / 100.0
    if confidence < 0.55:
        return None, confidence

    return best_item, confidence


def compare_rates(
    invoice: ExtractedInvoice,
    vendor_name: str,
    contract_data: VendorContractData,
) -> list[RateComparison]:
    """
    Compare every invoice line item against contracted rates.
    Returns one RateComparison per line item.
    """
    threshold = contract_data.policies.get("price_variance_threshold", 0.05)
    vendor_items = contract_data.get_all_items_for_vendor(vendor_name)
    results: list[RateComparison] = []

    for item in invoice.line_items:
        matched, confidence = _find_best_match(item, vendor_items)

        if matched is None:
            results.append(
                RateComparison(
                    invoice_item=item.description,
                    invoice_unit_price=item.unit_price,
                    contracted_item=None,
                    contracted_unit_price=None,
                    variance_pct=None,
                    within_threshold=False,
                    match_confidence=confidence,
                    notes=[
                        f"No contracted rate found for '{item.description}'. "
                        "This item requires manual review."
                    ],
                )
            )
            continue

        contracted_price = matched["contracted_unit_price"]
        if contracted_price == 0:
            variance = None
            within = False
            note = "Contracted price is $0 — cannot compute variance."
        else:
            variance = (item.unit_price - contracted_price) / contracted_price
            within = abs(variance) <= threshold
            note = (
                f"Variance {variance:+.1%} "
                f"({'within' if within else 'EXCEEDS'} "
                f"±{threshold:.0%} threshold)"
            )

        notes = [note]
        if confidence < 1.0:
            notes.append(
                f"Item matched via fuzzy logic: "
                f"'{item.description}' → '{matched['item_description']}' "
                f"(confidence {confidence:.2f})"
            )

        results.append(
            RateComparison(
                invoice_item=item.description,
                invoice_unit_price=item.unit_price,
                contracted_item=matched["item_description"],
                contracted_unit_price=contracted_price,
                variance_pct=round(variance, 4) if variance is not None else None,
                within_threshold=within,
                match_confidence=round(confidence, 4),
                notes=notes,
            )
        )

    return results
