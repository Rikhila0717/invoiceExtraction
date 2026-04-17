"""
Vendor-name validation using fuzzy string matching.

Strategy (layered, fast → slow):
  1. Exact match against canonical names.
  2. Exact match against known aliases.
  3. Fuzzy match (token_sort_ratio) against all names + aliases.

The best match above the configured threshold wins.
Below threshold → vendor is flagged as unrecognised.
"""

from __future__ import annotations

from thefuzz import fuzz

from src.excel_loader import VendorContractData
from src.models import VendorMatch


def _normalise(name: str) -> str:
    return " ".join(name.lower().split())


def validate_vendor(
    invoice_vendor: str,
    contract_data: VendorContractData,
    *,
    threshold: float | None = None,
) -> VendorMatch:
    """
    Match the invoice vendor against the approved list.
    Returns a VendorMatch with confidence and match details.
    """
    threshold = threshold or contract_data.policies.get(
        "vendor_match_threshold", 0.85
    )
    norm_invoice = _normalise(invoice_vendor)
    vendors = contract_data.get_all_vendor_names_and_aliases()

    best_score: float = 0.0
    best_name: str | None = None
    all_aliases_checked: list[str] = []

    for canonical, aliases in vendors:
        candidates = [canonical] + aliases
        all_aliases_checked.extend(candidates)

        for candidate in candidates:
            # Layer 1 & 2: exact normalised match
            if _normalise(candidate) == norm_invoice:
                return VendorMatch(
                    matched=True,
                    matched_vendor_name=canonical,
                    confidence=1.0,
                    aliases_checked=all_aliases_checked,
                    notes=[f"Exact match on '{candidate}'"],
                )

            # Layer 3: fuzzy match
            score = fuzz.token_sort_ratio(norm_invoice, _normalise(candidate))
            ratio = score / 100.0
            if ratio > best_score:
                best_score = ratio
                best_name = canonical

    matched = best_score >= threshold
    notes: list[str] = []
    if matched:
        notes.append(
            f"Fuzzy matched '{invoice_vendor}' → '{best_name}' "
            f"(score {best_score:.2f})"
        )
    else:
        notes.append(
            f"No approved vendor matched '{invoice_vendor}'. "
            f"Best candidate: '{best_name}' (score {best_score:.2f}, "
            f"below threshold {threshold:.2f})"
        )

    return VendorMatch(
        matched=matched,
        matched_vendor_name=best_name if matched else None,
        confidence=round(best_score, 4),
        aliases_checked=all_aliases_checked,
        notes=notes,
    )
