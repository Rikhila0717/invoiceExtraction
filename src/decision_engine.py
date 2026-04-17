"""
Decision engine — the "brain" of the pipeline.

Two layers work together:
  1. Rules-based pre-check: deterministic pass/fail on hard thresholds.
     This guarantees that certain violations can NEVER be auto-approved,
     regardless of what the LLM says.
  2. LLM reasoning: produces human-readable explanations, clarifying
     questions, and nuanced judgment for edge cases.

The rules layer gates the LLM — if rules say FLAG, the LLM cannot
override to APPROVE.  This is the "safety over automation" principle.
"""

from __future__ import annotations

import json
import logging

from openai import OpenAI

from src.config import GEMINI_API_KEY, LLM_BASE_URL, LLM_MODEL
from src.extractor import _llm_call_with_retry
from src.models import (
    Decision,
    DecisionStatus,
    ExtractedInvoice,
    RateComparison,
    VendorMatch,
)
from src.prompts import DECISION_SYSTEM, DECISION_USER

logger = logging.getLogger(__name__)


# ── Rules-based pre-check ────────────────────────────────────────────────

def _rules_check(
    invoice: ExtractedInvoice,
    vendor_match: VendorMatch,
    rate_comparisons: list[RateComparison],
    policies: dict,
) -> list[str]:
    """Return a list of hard-fail reasons (empty list = all rules pass)."""
    flags: list[str] = []

    if not vendor_match.matched:
        flags.append(
            f"Vendor '{invoice.vendor_name}' is not in the approved vendor list "
            f"(best match confidence: {vendor_match.confidence:.2f})."
        )

    for rc in rate_comparisons:
        if not rc.within_threshold:
            if rc.variance_pct is not None:
                flags.append(
                    f"'{rc.invoice_item}' price variance {rc.variance_pct:+.1%} "
                    f"exceeds ±{policies.get('price_variance_threshold', 0.05):.0%} "
                    f"threshold (invoice ${rc.invoice_unit_price:.2f} vs "
                    f"contracted ${rc.contracted_unit_price:.2f})."
                )
            else:
                flags.append(
                    f"'{rc.invoice_item}' has no contracted rate for comparison."
                )

    if invoice.shipping > policies.get("max_shipping", 30.0):
        flags.append(
            f"Shipping ${invoice.shipping:.2f} exceeds "
            f"max allowed ${policies.get('max_shipping', 30.0):.2f}."
        )

    if invoice.total > policies.get("auto_approve_max_total", 5000.0):
        flags.append(
            f"Invoice total ${invoice.total:.2f} exceeds "
            f"auto-approve ceiling ${policies.get('auto_approve_max_total', 5000.0):.2f}."
        )

    if invoice.extraction_confidence < 0.80:
        flags.append(
            f"Extraction confidence is low ({invoice.extraction_confidence:.2f}). "
            "Data may be unreliable."
        )

    # Tax sanity check (skip if zero tax — may be legitimately exempt)
    if invoice.tax > 0 and invoice.subtotal > 0:
        effective_rate = invoice.tax / invoice.subtotal
        expected_rate = policies.get("tax_rate", 0.0825)
        if abs(effective_rate - expected_rate) > 0.02:
            flags.append(
                f"Tax rate appears to be {effective_rate:.1%} "
                f"(expected ~{expected_rate:.1%}). Verify tax calculation."
            )

    return flags


# ── LLM decision layer ──────────────────────────────────────────────────

def make_decision(
    invoice: ExtractedInvoice,
    vendor_match: VendorMatch,
    rate_comparisons: list[RateComparison],
    policies: dict,
    *,
    api_key: str | None = None,
    model: str | None = None,
) -> Decision:
    """
    Produce the final APPROVED / FLAGGED decision.

    The rules layer runs first and may force a FLAG even before the LLM
    is consulted.  The LLM then provides reasoning and clarifying questions.
    """
    hard_flags = _rules_check(invoice, vendor_match, rate_comparisons, policies)

    # Build policy parameters for prompt
    vt = policies.get("price_variance_threshold", 0.05) * 100
    tr = policies.get("tax_rate", 0.0825) * 100
    ms = policies.get("max_shipping", 30.0)
    am = policies.get("auto_approve_max_total", 5000.0)
    vm = policies.get("vendor_match_threshold", 0.85)

    system_prompt = DECISION_SYSTEM.format(
        vendor_threshold=vm,
        variance_threshold_pct=vt,
        auto_approve_max=am,
    )
    user_prompt = DECISION_USER.format(
        extracted_json=invoice.model_dump_json(indent=2),
        vendor_json=vendor_match.model_dump_json(indent=2),
        rates_json=json.dumps(
            [r.model_dump() for r in rate_comparisons], indent=2
        ),
        variance_threshold_pct=vt,
        tax_rate_pct=tr,
        max_shipping=ms,
        auto_approve_max=am,
    )

    client = OpenAI(
        api_key=api_key or GEMINI_API_KEY,
        base_url=LLM_BASE_URL,
    )
    raw_content = _llm_call_with_retry(
        client,
        model=model or LLM_MODEL,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.0,
    )

    raw = json.loads(raw_content)
    llm_decision = Decision.model_validate(raw)

    # Safety gate: rules can only escalate, never downgrade
    if hard_flags:
        llm_decision.status = DecisionStatus.FLAGGED
        existing = set(llm_decision.flags)
        for f in hard_flags:
            if f not in existing:
                llm_decision.flags.append(f)

    llm_decision.variance_detected = any(
        not rc.within_threshold for rc in rate_comparisons
    )
    llm_decision.vendor_match_confidence = vendor_match.confidence

    return llm_decision
