"""
Streamlit UI — a polished, interactive invoice reconciliation dashboard.

Run:  streamlit run app.py

Supports deep-linking via ?job_id=xxx to load a stored result directly
(used by n8n to email the user a dashboard link).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import streamlit as st

from src.config import DATA_DIR, EXCEL_PATH, INVOICES_DIR
from src.excel_loader import VendorContractData
from src.job_store import JobStore
from src.models import ProcessingResult
from src.pipeline import process_invoice

# ── Detect deep-link mode early (before page config) ─────────────────────
_query = st.query_params
_is_job_view = bool(_query.get("job_id"))

# ── Page config ──────────────────────────────────────────────────────────
st.set_page_config(
    page_title="StackBirds · Invoice Agent",
    page_icon="🦅",
    layout="wide",
    initial_sidebar_state="collapsed" if _is_job_view else "expanded",
)

# ── Custom CSS ───────────────────────────────────────────────────────────
st.markdown("""
<style>
/* ── Global ─────────────────────────────────────────────── */
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
html, body, [class*="st-"] { font-family: 'Inter', sans-serif; }

/* ── Hide Streamlit default chrome ─────────────────────── */
#MainMenu { visibility: hidden; }
header[data-testid="stHeader"] { display: none; }
.stDeployButton { display: none; }
footer { visibility: hidden; }

/* ── Animated gradient header ───────────────────────────── */
.hero {
    background: linear-gradient(135deg, #4F46E5 0%, #7C3AED 50%, #4F46E5 100%);
    background-size: 200% 200%;
    animation: gradient-shift 6s ease infinite;
    padding: 2rem 2.5rem;
    border-radius: 16px;
    margin-bottom: 1.5rem;
    color: white;
}
.hero h1 { margin: 0; font-size: 2rem; font-weight: 700; }
.hero p  { margin: .4rem 0 0; opacity: .85; font-size: 1rem; }
@keyframes gradient-shift {
    0%   { background-position: 0% 50%; }
    50%  { background-position: 100% 50%; }
    100% { background-position: 0% 50%; }
}

/* ── Decision badges ────────────────────────────────────── */
.badge {
    display: inline-block; padding: .5rem 1.5rem; border-radius: 999px;
    font-weight: 700; font-size: 1.3rem; letter-spacing: .05em;
    animation: pop-in .4s cubic-bezier(.34,1.56,.64,1);
}
.badge-approved { background: #D1FAE5; color: #065F46; }
.badge-flagged  { background: #FEE2E2; color: #991B1B; }
@keyframes pop-in {
    0% { transform: scale(0.5); opacity: 0; }
    100% { transform: scale(1); opacity: 1; }
}

/* ── Pipeline step indicator ────────────────────────────── */
.pipeline-step {
    display: inline-flex; align-items: center; gap: .4rem;
    padding: .35rem .9rem; border-radius: 8px; font-size: .85rem;
    font-weight: 600; margin-right: .5rem; transition: all .3s;
}
.step-done    { background: #D1FAE5; color: #065F46; }
.step-active  { background: #DBEAFE; color: #1E40AF; animation: pulse 1.2s infinite; }
.step-pending { background: #F1F5F9; color: #94A3B8; }
@keyframes pulse {
    0%, 100% { box-shadow: 0 0 0 0 rgba(79,70,229,.4); }
    50%      { box-shadow: 0 0 0 8px rgba(79,70,229,0); }
}

/* ── Metric cards ───────────────────────────────────────── */
.metric-card {
    border: 1px solid var(--text-color, #333); border-radius: 12px;
    padding: 1.2rem; text-align: center; transition: transform .2s;
    opacity: 0.92;
}
.metric-card:hover { transform: translateY(-2px); box-shadow: 0 4px 12px rgba(0,0,0,.12); }
.metric-label { font-size: .8rem; font-weight: 500; text-transform: uppercase; opacity: 0.6; }
.metric-value { font-size: 1.8rem; font-weight: 700; margin-top: .2rem; }

/* ── Variance cells ─────────────────────────────────────── */
.var-ok   { color: #059669; background: #D1FAE5; padding: 2px 8px; border-radius: 4px; font-weight: 600; }
.var-warn { color: #B45309; background: #FEF3C7; padding: 2px 8px; border-radius: 4px; font-weight: 600; }
.var-bad  { color: #DC2626; background: #FEE2E2; padding: 2px 8px; border-radius: 4px; font-weight: 600; }
@media (prefers-color-scheme: dark) {
    .var-ok   { color: #34D399; background: rgba(16,185,129,0.15); }
    .var-warn { color: #FBBF24; background: rgba(251,191,36,0.15); }
    .var-bad  { color: #F87171; background: rgba(248,113,113,0.15); }
}

/* ── Audit timeline ─────────────────────────────────────── */
.audit-entry {
    border-left: 3px solid #7C3AED; padding: .6rem 1rem; margin-bottom: .5rem;
    border-radius: 0 8px 8px 0; font-size: .85rem;
}
.audit-step { font-weight: 600; color: #7C3AED; }
.audit-action { opacity: 0.85; }
.audit-time { opacity: 0.5; font-size: .75rem; }
</style>
""", unsafe_allow_html=True)


# ── Helper functions ─────────────────────────────────────────────────────

def _var_class(pct: float | None) -> str:
    if pct is None:
        return "var-bad"
    if abs(pct) <= 0.03:
        return "var-ok"
    if abs(pct) <= 0.05:
        return "var-warn"
    return "var-bad"


def _render_pipeline(step_idx: int, steps: list[str]) -> str:
    parts = []
    for i, name in enumerate(steps):
        if i < step_idx:
            cls = "step-done"
            icon = "✓"
        elif i == step_idx:
            cls = "step-active"
            icon = "⟳"
        else:
            cls = "step-pending"
            icon = "○"
        parts.append(f'<span class="pipeline-step {cls}">{icon} {name}</span>')
    arrow = ' <span style="color:#94A3B8;">→</span> '
    return arrow.join(parts)


STEPS = ["Extract", "Validate Vendor", "Compare Rates", "Decide"]


def _render_result(result: ProcessingResult, file_name: str) -> None:
    """Render a full ProcessingResult into the dashboard (reusable for live & stored results)."""
    st.markdown(f"---\n## {file_name}")

    # ── Decision badge ───────────────────────────────────────────
    status = result.decision.status.value
    badge_map = {"APPROVED": "badge-approved", "FLAGGED": "badge-flagged", "INVALID": "badge-flagged"}
    badge_cls = badge_map.get(status, "badge-flagged")
    st.markdown(
        f'<div style="text-align:center;margin:1rem 0;">'
        f'<span class="badge {badge_cls}">{status}</span>'
        f"</div>",
        unsafe_allow_html=True,
    )

    if status == "INVALID":
        st.error("This document was determined to not be a valid invoice.")
        for flag in result.decision.flags:
            st.warning(flag)
        st.markdown("#### Audit Trail")
        for entry in result.audit_trail:
            ts = entry.timestamp[:19].replace("T", " ")
            st.markdown(
                f'<div class="audit-entry">'
                f'<span class="audit-step">[{entry.step}]</span> '
                f'<span class="audit-action">{entry.action}</span> '
                f'<span class="audit-time">&mdash; {ts}</span>'
                f"</div>",
                unsafe_allow_html=True,
            )
        return

    # ── Metric cards ─────────────────────────────────────────────
    m1, m2, m3, m4 = st.columns(4)
    with m1:
        st.markdown(
            f'<div class="metric-card"><div class="metric-label">Total</div>'
            f'<div class="metric-value">${result.extracted_data.total:,.2f}</div></div>',
            unsafe_allow_html=True,
        )
    with m2:
        st.markdown(
            f'<div class="metric-card"><div class="metric-label">Vendor Confidence</div>'
            f'<div class="metric-value">{result.vendor_match.confidence:.0%}</div></div>',
            unsafe_allow_html=True,
        )
    with m3:
        flagged_items = sum(
            1 for rc in result.rate_comparisons if not rc.within_threshold
        )
        st.markdown(
            f'<div class="metric-card"><div class="metric-label">Flagged Items</div>'
            f'<div class="metric-value">{flagged_items}/{len(result.rate_comparisons)}</div></div>',
            unsafe_allow_html=True,
        )
    with m4:
        st.markdown(
            f'<div class="metric-card"><div class="metric-label">Extraction Confidence</div>'
            f'<div class="metric-value">{result.extracted_data.extraction_confidence:.0%}</div></div>',
            unsafe_allow_html=True,
        )

    # ── Tabs ─────────────────────────────────────────────────────
    tab1, tab2, tab3, tab4 = st.tabs(
        ["Comparison", "Decision Payload", "Audit Trail", "Extracted Data"]
    )

    with tab1:
        st.markdown("#### Line-by-Line Rate Comparison")
        rows_html = ""
        for rc in result.rate_comparisons:
            var_str = f"{rc.variance_pct:+.1%}" if rc.variance_pct is not None else "N/A"
            cls = _var_class(rc.variance_pct)
            contracted = f"${rc.contracted_unit_price:,.2f}" if rc.contracted_unit_price else "—"
            matched_to = rc.contracted_item or "—"
            ok_icon = '<span style="color:#059669;">&#10003;</span>' if rc.within_threshold else '<span style="color:#DC2626;">&#10007;</span>'
            row_bg = "" if rc.within_threshold else "background:rgba(220,38,38,0.05);"
            rows_html += (
                f'<tr style="{row_bg}border-bottom:1px solid rgba(128,128,128,0.15);">'
                f'<td style="padding:10px 12px;">{rc.invoice_item}</td>'
                f'<td style="padding:10px 12px;text-align:right">${rc.invoice_unit_price:,.2f}</td>'
                f'<td style="padding:10px 12px;">{matched_to}</td>'
                f'<td style="padding:10px 12px;text-align:right">{contracted}</td>'
                f'<td style="padding:10px 12px;text-align:center"><span class="{cls}">{var_str}</span></td>'
                f'<td style="padding:10px 12px;text-align:center">{ok_icon}</td>'
                f'<td style="padding:10px 12px;font-size:.8rem;opacity:0.6;">{"; ".join(rc.notes)}</td>'
                f'</tr>'
            )
        st.markdown(f"""
<div style="overflow-x:auto;">
<table style="width:100%;border-collapse:collapse;font-size:.9rem;border:1px solid rgba(128,128,128,0.2);border-radius:8px;">
<thead><tr style="background:rgba(128,128,128,0.1);">
    <th style="padding:12px;text-align:left;font-weight:600;white-space:nowrap;">Invoice Item</th>
    <th style="padding:12px;text-align:right;font-weight:600;white-space:nowrap;">Invoice $</th>
    <th style="padding:12px;text-align:left;font-weight:600;white-space:nowrap;">Matched Contract Item</th>
    <th style="padding:12px;text-align:right;font-weight:600;white-space:nowrap;">Contracted $</th>
    <th style="padding:12px;text-align:center;font-weight:600;white-space:nowrap;">Variance</th>
    <th style="padding:12px;text-align:center;font-weight:600;white-space:nowrap;">OK?</th>
    <th style="padding:12px;text-align:left;font-weight:600;">Notes</th>
</tr></thead>
<tbody>{rows_html}</tbody>
</table>
</div>
        """, unsafe_allow_html=True)

        st.markdown("#### Tax & Shipping")
        col_a, col_b = st.columns(2)
        with col_a:
            effective_tax = (
                result.extracted_data.tax / result.extracted_data.subtotal * 100
                if result.extracted_data.subtotal > 0
                else 0
            )
            st.metric("Tax", f"${result.extracted_data.tax:,.2f}", f"{effective_tax:.2f}% effective rate")
        with col_b:
            st.metric("Shipping", f"${result.extracted_data.shipping:,.2f}")

    with tab2:
        st.markdown("#### Structured Decision Payload")
        st.json(result.decision.model_dump())
        if result.decision.flags:
            st.markdown("#### Flags")
            for f in result.decision.flags:
                st.error(f)
        if result.decision.clarifying_questions:
            st.markdown("#### Clarifying Questions")
            for q in result.decision.clarifying_questions:
                st.warning(q)
        st.markdown("#### Reasoning")
        st.info(result.decision.reasoning)

    with tab3:
        st.markdown("#### Audit Trail")
        for entry in result.audit_trail:
            ts = entry.timestamp[:19].replace("T", " ")
            details_html = ""
            if entry.details:
                detail_str = json.dumps(entry.details, indent=2)
                details_html = (
                    f'<details style="margin-top:6px;">'
                    f'<summary style="cursor:pointer;color:#7C3AED;font-size:.8rem;font-weight:500;">View details</summary>'
                    f'<pre style="margin-top:6px;padding:8px;background:rgba(0,0,0,0.2);border-radius:6px;'
                    f'font-size:.75rem;color:#CBD5E1;overflow-x:auto;white-space:pre-wrap;">{detail_str}</pre>'
                    f'</details>'
                )
            st.markdown(
                f'<div class="audit-entry">'
                f'<span class="audit-step">[{entry.step}]</span> '
                f'<span class="audit-action">{entry.action}</span> '
                f'<span class="audit-time">&mdash; {ts}</span>'
                f'{details_html}'
                f"</div>",
                unsafe_allow_html=True,
            )

    with tab4:
        st.markdown("#### Extracted Invoice Data")
        st.json(result.extracted_data.model_dump())

    # ── Download buttons ─────────────────────────────────────────
    st.markdown("---")
    d1, d2 = st.columns(2)
    with d1:
        st.download_button(
            "Download Decision JSON",
            data=json.dumps(result.decision.model_dump(), indent=2),
            file_name=f"{Path(file_name).stem}_decision.json",
            mime="application/json",
        )
    with d2:
        st.download_button(
            "Download Full Result",
            data=result.model_dump_json(indent=2),
            file_name=f"{Path(file_name).stem}_full_result.json",
            mime="application/json",
        )


# ── Sidebar (only for interactive mode, not deep-link) ───────────────────

if not _is_job_view:
    with st.sidebar:
        st.markdown("### Invoice Input")
        upload_mode = st.radio(
            "Source", ["Sample invoices", "Upload PDF"], label_visibility="collapsed"
        )

        if upload_mode == "Upload PDF":
            uploaded = st.file_uploader("Upload invoice PDF", type=["pdf"])
        else:
            uploaded = None
            sample_files = sorted(INVOICES_DIR.glob("*.pdf"))
            selected_samples = st.multiselect(
                "Select invoices",
                [f.name for f in sample_files],
                default=[f.name for f in sample_files],
            )

        st.markdown("---")
        st.markdown("### Settings")
        excel_path = st.text_input("Excel path", value=str(EXCEL_PATH))
        st.markdown("---")
        st.markdown(
            '<p style="font-size:.75rem;color:#94A3B8;">StackBirds Invoice Reconciliation Agent v1.0</p>',
            unsafe_allow_html=True,
        )
        run_btn = st.button("Run Pipeline", use_container_width=True, type="primary")
else:
    run_btn = False
    upload_mode = None
    uploaded = None
    selected_samples = []
    excel_path = str(EXCEL_PATH)

# ── Hero header ──────────────────────────────────────────────────────────

st.markdown(
    '<div class="hero">'
    "<h1>🦅 StackBirds Invoice Agent</h1>"
    "<p>AI-powered invoice reconciliation — extract, validate, compare, decide.</p>"
    "</div>",
    unsafe_allow_html=True,
)


# ── Deep-link: ?job_id=xxx ───────────────────────────────────────────────

query_params = st.query_params
job_id = query_params.get("job_id")

if job_id:
    store = JobStore()
    job = store.get(job_id)
    if not job:
        st.error(f"Job '{job_id}' not found.")
        st.stop()
    if not job.result:
        st.info(f"Job '{job_id}' is still **{job.status.value}**. Refresh this page to check again.")
        st.stop()

    try:
        result = ProcessingResult.model_validate(job.result)
    except Exception as e:
        st.error(f"Could not load stored result: {e}")
        st.stop()

    st.markdown(
        f'<p style="color:#64748B;font-size:.85rem;">Viewing stored result for job <code>{job_id}</code> '
        f'(processed {job.updated_at[:19].replace("T", " ")} UTC)</p>',
        unsafe_allow_html=True,
    )
    _render_result(result, job.filename)

# ── Main interactive processing ──────────────────────────────────────────

elif run_btn:
    files_to_process: list[tuple[str, Path | None]] = []
    if upload_mode == "Upload PDF" and uploaded is not None:
        tmp_path = Path("/tmp") / uploaded.name
        tmp_path.write_bytes(uploaded.getvalue())
        files_to_process.append((uploaded.name, tmp_path))
    elif upload_mode == "Sample invoices":
        for name in selected_samples:
            files_to_process.append((name, INVOICES_DIR / name))

    if not files_to_process:
        st.warning("No invoices selected.")
        st.stop()

    contract_data = VendorContractData(excel_path)
    st.success(
        f"Loaded **{len(contract_data.approved_vendors)}** vendors, "
        f"**{len(contract_data.contracted_rates)}** contracted items."
    )

    for file_name, file_path in files_to_process:
        pipeline_placeholder = st.empty()
        for step_i in range(len(STEPS)):
            pipeline_placeholder.markdown(
                _render_pipeline(step_i, STEPS), unsafe_allow_html=True
            )
            time.sleep(0.3)

        with st.spinner("Processing..."):
            try:
                result = process_invoice(file_path, contract_data)
            except Exception as e:
                st.error(f"Pipeline failed: {e}")
                continue

        pipeline_placeholder.markdown(
            _render_pipeline(len(STEPS), STEPS), unsafe_allow_html=True
        )
        _render_result(result, file_name)

else:
    st.markdown(
        '<p style="text-align:center;color:#94A3B8;margin-top:3rem;font-size:1.1rem;">'
        "Select invoices and click <b>Run Pipeline</b> to begin."
        "</p>",
        unsafe_allow_html=True,
    )
