"""
Invoice text extraction pipeline:

  1. Pull raw text from a PDF with pdfplumber (fast, no API cost).
  2. Feed that text to Gemini (via OpenAI-compatible endpoint) with a
     strict JSON-output prompt.
  3. Parse the LLM response into an ExtractedInvoice model.

If pdfplumber yields no text (image-only PDF), the module notes the
failure and can be extended to pass the image directly to Gemini vision.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pdfplumber
from openai import OpenAI

from src.config import GEMINI_API_KEY, LLM_BASE_URL, LLM_MODEL
from src.models import ExtractedInvoice
from src.prompts import EXTRACTION_SYSTEM, EXTRACTION_USER

logger = logging.getLogger(__name__)

MAX_RETRIES = 4
BASE_DELAY = 2.0

MINIMUM_CONFIDENCE = 0.40


class InvalidInvoiceError(Exception):
    """Raised when an extracted document does not look like a valid invoice."""

    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons
        super().__init__(
            "The uploaded document does not appear to be a valid invoice: "
            + "; ".join(reasons)
        )


def validate_extraction(invoice: ExtractedInvoice) -> list[str]:
    """
    Post-extraction gate — returns a list of reasons the document
    is NOT a valid invoice. Empty list means it passed.
    """
    problems: list[str] = []

    if invoice.extraction_confidence < MINIMUM_CONFIDENCE:
        problems.append(
            f"Extraction confidence is very low ({invoice.extraction_confidence:.0%})"
        )
    if not invoice.line_items:
        problems.append("No line items were extracted")
    if not invoice.vendor_name:
        problems.append("No vendor name was found")
    if not invoice.total:
        problems.append("Invoice total is zero or missing")

    return problems


def extract_text_from_pdf(pdf_path: str | Path) -> str:
    """Return the full text content of a PDF using pdfplumber."""
    text_parts: list[str] = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                text_parts.append(page_text)
    return "\n".join(text_parts)


def extract_invoice(
    pdf_path: str | Path,
    *,
    api_key: str | None = None,
    model: str | None = None,
) -> ExtractedInvoice:
    """
    End-to-end: PDF → structured ExtractedInvoice.

    Raises ValueError when the PDF contains no extractable text.
    """
    raw_text = extract_text_from_pdf(pdf_path)
    if not raw_text.strip():
        raise ValueError(
            f"No text could be extracted from {pdf_path}. "
            "Image-only PDFs require vision-based extraction (not yet enabled)."
        )

    logger.info("Extracted %d chars from %s", len(raw_text), pdf_path)
    return _llm_extract(raw_text, api_key=api_key, model=model)


def _llm_call_with_retry(client: OpenAI, **kwargs) -> str:
    """Make an LLM call with exponential backoff on transient errors (503, 429)."""
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = client.chat.completions.create(**kwargs)
            return response.choices[0].message.content  # type: ignore[return-value]
        except Exception as e:
            err_str = str(e)
            is_transient = any(code in err_str for code in ("503", "429", "UNAVAILABLE", "high demand"))
            if is_transient and attempt < MAX_RETRIES:
                delay = BASE_DELAY * (2 ** attempt)
                logger.warning(
                    "LLM call failed (attempt %d/%d), retrying in %.1fs: %s",
                    attempt + 1, MAX_RETRIES + 1, delay, err_str[:200],
                )
                time.sleep(delay)
            else:
                raise


def _llm_extract(
    invoice_text: str,
    *,
    api_key: str | None = None,
    model: str | None = None,
) -> ExtractedInvoice:
    """Call the LLM to parse raw invoice text into structured JSON."""
    client = OpenAI(
        api_key=api_key or GEMINI_API_KEY,
        base_url=LLM_BASE_URL,
    )
    user_prompt = EXTRACTION_USER.format(invoice_text=invoice_text)

    raw_json = _llm_call_with_retry(
        client,
        model=model or LLM_MODEL,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": EXTRACTION_SYSTEM},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.0,
    )

    logger.debug("LLM extraction response: %s", raw_json)
    parsed = json.loads(raw_json)  # type: ignore[arg-type]
    return ExtractedInvoice.model_validate(parsed)
