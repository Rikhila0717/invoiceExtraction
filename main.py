"""
CLI entry-point — run one or more invoices through the pipeline and
print a rich, colour-coded reconciliation report to the terminal.

Usage:
    python main.py                              # process all sample invoices
    python main.py data/invoices/invoice_clean.pdf  # process a single file
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from src.config import EXCEL_PATH, INVOICES_DIR, OUTPUT_DIR
from src.excel_loader import VendorContractData
from src.models import ProcessingResult
from src.pipeline import process_invoice

console = Console()


def _status_style(status: str) -> tuple[str, str]:
    if status == "APPROVED":
        return "bold green", "[✓ APPROVED]"
    return "bold red", "[⚠ FLAGGED]"


def _variance_colour(pct: float | None) -> str:
    if pct is None:
        return "dim"
    if abs(pct) <= 0.03:
        return "green"
    if abs(pct) <= 0.05:
        return "yellow"
    return "red"


def print_result(result: ProcessingResult) -> None:
    """Print a beautiful reconciliation report for one invoice."""
    style, badge = _status_style(result.decision.status.value)

    # ── Header ───────────────────────────────────────────────────────
    console.print()
    console.rule(f"[bold]{result.invoice_file}[/bold]")
    console.print(
        Panel(
            f"[{style}]{badge}[/{style}]  "
            f"Vendor: {result.extracted_data.vendor_name}  |  "
            f"Invoice: {result.extracted_data.invoice_number}  |  "
            f"Total: ${result.extracted_data.total:,.2f}",
            title="Decision",
            border_style=style.split()[-1],
        )
    )

    # ── Rate comparison table ────────────────────────────────────────
    table = Table(
        title="Line-Item Rate Comparison",
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("Invoice Item", min_width=24)
    table.add_column("Invoice Price", justify="right")
    table.add_column("Contracted Price", justify="right")
    table.add_column("Variance", justify="right")
    table.add_column("Status", justify="center")

    for rc in result.rate_comparisons:
        colour = _variance_colour(rc.variance_pct)
        var_str = f"{rc.variance_pct:+.1%}" if rc.variance_pct is not None else "N/A"
        status_str = "✓" if rc.within_threshold else "✗"
        status_col = "green" if rc.within_threshold else "red"
        contracted = (
            f"${rc.contracted_unit_price:,.2f}"
            if rc.contracted_unit_price is not None
            else "—"
        )
        table.add_row(
            rc.invoice_item,
            f"${rc.invoice_unit_price:,.2f}",
            contracted,
            Text(var_str, style=colour),
            Text(status_str, style=status_col),
        )

    console.print(table)

    # ── Flags & clarifying questions ─────────────────────────────────
    if result.decision.flags:
        console.print("\n[bold red]Flags:[/bold red]")
        for f in result.decision.flags:
            console.print(f"  • {f}")

    if result.decision.clarifying_questions:
        console.print("\n[bold yellow]Clarifying Questions:[/bold yellow]")
        for q in result.decision.clarifying_questions:
            console.print(f"  ? {q}")

    # ── Reasoning ────────────────────────────────────────────────────
    console.print(
        Panel(result.decision.reasoning, title="Reasoning", border_style="blue")
    )

    # ── Vendor match ─────────────────────────────────────────────────
    vm = result.vendor_match
    console.print(
        f"  Vendor match: {'✓' if vm.matched else '✗'} "
        f"({vm.matched_vendor_name or 'none'}, "
        f"confidence {vm.confidence:.2f})"
    )


def save_outputs(result: ProcessingResult) -> None:
    """Persist the JSON payload and audit trail to the output directory."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = Path(result.invoice_file).stem

    payload_path = OUTPUT_DIR / f"{stem}_decision.json"
    payload_path.write_text(
        json.dumps(result.decision.model_dump(), indent=2)
    )

    full_path = OUTPUT_DIR / f"{stem}_full_result.json"
    full_path.write_text(result.model_dump_json(indent=2))

    audit_path = OUTPUT_DIR / f"{stem}_audit.json"
    audit_path.write_text(
        json.dumps([e.model_dump() for e in result.audit_trail], indent=2)
    )

    console.print(f"  [dim]Saved → {payload_path.name}, {full_path.name}, {audit_path.name}[/dim]")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s  %(message)s",
    )

    # Determine which invoices to process
    if len(sys.argv) > 1:
        pdf_paths = [Path(p) for p in sys.argv[1:]]
    else:
        pdf_paths = sorted(INVOICES_DIR.glob("*.pdf"))

    if not pdf_paths:
        console.print("[red]No invoice PDFs found.[/red]")
        sys.exit(1)

    # Load reference data once
    console.print(f"\n[bold]Loading vendor contracts from[/bold] {EXCEL_PATH}")
    contract_data = VendorContractData(EXCEL_PATH)
    console.print(
        f"  {len(contract_data.approved_vendors)} approved vendors, "
        f"{len(contract_data.contracted_rates)} contracted items loaded.\n"
    )

    # Process each invoice
    for pdf in pdf_paths:
        console.print(f"[bold cyan]Processing:[/bold cyan] {pdf.name}")
        try:
            result = process_invoice(pdf, contract_data)
            print_result(result)
            save_outputs(result)
        except Exception as exc:
            console.print(f"[bold red]Error processing {pdf.name}:[/bold red] {exc}")
            continue

    console.print("\n[bold green]Done.[/bold green]\n")


if __name__ == "__main__":
    main()
