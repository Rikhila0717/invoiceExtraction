"""
Central configuration — loads .env and provides typed settings for every module.
All thresholds have sane defaults that can be overridden by the Excel policy sheet.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# ── Paths ────────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
INVOICES_DIR = DATA_DIR / "invoices"
EXCEL_PATH = DATA_DIR / "Stackbirds_Assignment_Invoice_Extract_100_Rows.xlsx"
OUTPUT_DIR = PROJECT_ROOT / "output"

# ── LLM (Gemini via OpenAI-compatible endpoint) ─────────────────────────
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
LLM_MODEL: str = os.getenv("LLM_MODEL", "gemini-2.5-flash")
LLM_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai/"

# ── Default thresholds (overridden by Excel "Policies" sheet) ────────────
DEFAULT_VARIANCE_THRESHOLD: float = 0.05        # 5 %
DEFAULT_VENDOR_MATCH_THRESHOLD: float = 0.85     # fuzzy-match score
DEFAULT_TAX_RATE: float = 0.0825                 # 8.25 %
DEFAULT_MAX_SHIPPING: float = 30.00
DEFAULT_AUTO_APPROVE_MAX_TOTAL: float = 5000.00
