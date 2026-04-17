"""
Pipeline orchestrator — the single entry-point for processing an invoice.

Architecture: sequential 4-step pipeline with LLM-augmented extraction
and decision layers, deterministic validation in between.

    PDF ──► [Extract (LLM)] ──► [Validate Vendor] ──► [Compare Rates]
                                                            │
                              ◄── [Decide (rules + LLM)] ◄──┘
                              │
                        ProcessingResult + AuditTrail

Design choices:
  • Single orchestrating pipeline (not multi-agent) because every step
    depends on the previous — no parallelism opportunity.
  • LLMs are used ONLY where they add value: unstructured-text extraction
    and nuanced decision reasoning.
  • Deterministic code handles math and fuzzy matching — those must be
    repeatable and auditable.
  • The audit trail captures every step, enabling full explainability.
"""

from __future__ import annotations

import logging
from pathlib import Path

from src.audit import AuditTrail
from src.decision_engine import make_decision
from src.excel_loader import VendorContractData
from src.extractor import InvalidInvoiceError, extract_invoice, validate_extraction
from src.models import Decision, DecisionStatus, ProcessingResult, VendorMatch
from src.rate_comparator import compare_rates
from src.vendor_validator import validate_vendor

logger = logging.getLogger(__name__)


def process_invoice(
    pdf_path: str | Path,
    contract_data: VendorContractData,
    *,
    api_key: str | None = None,
    model: str | None = None,
) -> ProcessingResult:
    """
    Run the full invoice reconciliation pipeline.

    Args:
        pdf_path: Path to the invoice PDF.
        contract_data: Pre-loaded vendor contract reference data.
        api_key: Optional OpenAI API key override.
        model: Optional model name override.

    Returns:
        A ProcessingResult containing extracted data, validation results,
        the approve/flag decision, and a complete audit trail.
    """
    audit = AuditTrail()
    pdf_path = Path(pdf_path)

    # ── Step 1: Extract structured data from invoice ─────────────────
    audit.log(
        step="extraction",
        action="Starting invoice data extraction",
        details={"file": pdf_path.name},
    )

    extracted = extract_invoice(pdf_path, api_key=api_key, model=model)

    audit.log(
        step="extraction",
        action="Extraction complete",
        details={
            "vendor": extracted.vendor_name,
            "invoice_number": extracted.invoice_number,
            "line_item_count": len(extracted.line_items),
            "total": extracted.total,
            "uncertainties": extracted.uncertainties,
        },
        confidence=extracted.extraction_confidence,
    )

    # ── Validity gate — reject non-invoices early ────────────────────
    problems = validate_extraction(extracted)
    if problems:
        audit.log(
            step="validation_gate",
            action="Document failed invoice validity check",
            details={"problems": problems},
            confidence=extracted.extraction_confidence,
        )
        return ProcessingResult(
            invoice_file=pdf_path.name,
            extracted_data=extracted,
            vendor_match=VendorMatch(matched=False, confidence=0.0),
            rate_comparisons=[],
            decision=Decision(
                status=DecisionStatus.INVALID,
                vendor_match_confidence=0.0,
                variance_detected=False,
                flags=problems,
                reasoning=(
                    "The uploaded document does not appear to be a valid "
                    "invoice. " + "; ".join(problems) + "."
                ),
            ),
            audit_trail=audit.to_list(),
        )

    # ── Step 2: Validate vendor against approved list ────────────────
    audit.log(
        step="vendor_validation",
        action="Matching vendor against approved list",
        details={"invoice_vendor": extracted.vendor_name},
    )

    vendor_match = validate_vendor(extracted.vendor_name, contract_data)

    audit.log(
        step="vendor_validation",
        action="Vendor validation complete",
        details={
            "matched": vendor_match.matched,
            "matched_to": vendor_match.matched_vendor_name,
            "notes": vendor_match.notes,
        },
        confidence=vendor_match.confidence,
    )

    # ── Step 3: Compare line-item rates ──────────────────────────────
    matched_vendor = vendor_match.matched_vendor_name or extracted.vendor_name

    audit.log(
        step="rate_comparison",
        action="Comparing invoice rates against contracted rates",
        details={"using_vendor": matched_vendor},
    )

    rate_comparisons = compare_rates(extracted, matched_vendor, contract_data)

    for rc in rate_comparisons:
        audit.log(
            step="rate_comparison",
            action=f"Compared '{rc.invoice_item}'",
            details={
                "invoice_price": rc.invoice_unit_price,
                "contracted_price": rc.contracted_unit_price,
                "variance": rc.variance_pct,
                "within_threshold": rc.within_threshold,
                "notes": rc.notes,
            },
            confidence=rc.match_confidence,
        )

    # ── Step 4: Make decision ────────────────────────────────────────
    audit.log(
        step="decision",
        action="Running decision engine (rules + LLM reasoning)",
    )

    decision = make_decision(
        extracted,
        vendor_match,
        rate_comparisons,
        contract_data.policies,
        api_key=api_key,
        model=model,
    )

    audit.log(
        step="decision",
        action=f"Decision: {decision.status.value}",
        details={
            "flags": decision.flags,
            "clarifying_questions": decision.clarifying_questions,
            "reasoning_preview": decision.reasoning[:200],
        },
        confidence=decision.vendor_match_confidence,
    )

    return ProcessingResult(
        invoice_file=pdf_path.name,
        extracted_data=extracted,
        vendor_match=vendor_match,
        rate_comparisons=rate_comparisons,
        decision=decision,
        audit_trail=audit.to_list(),
    )
