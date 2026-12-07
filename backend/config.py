"""PromptPrint configuration. Everything model- or assumption-related lives here."""
import os
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
# Mock mode lets the whole app run (and demo) with no key. Real mode as soon as a key exists.
MOCK_REQUESTED = os.getenv("PROMPTPRINT_MOCK", "").lower() in ("1", "true", "yes")
if os.getenv("PROMPTPRINT_REQUIRE_PROVIDER", "") == "1" and not MOCK_REQUESTED and not API_KEY:
    raise RuntimeError("Configure OPENAI_API_KEY or explicitly enable PROMPTPRINT_MOCK=1")
MOCK = MOCK_REQUESTED or not API_KEY

TIERS = ["nano", "mini", "full"]
MODELS = {
    "nano": os.getenv("MODEL_NANO", "gpt-5-nano"),
    "mini": os.getenv("MODEL_MINI", "gpt-5-mini"),
    "full": os.getenv("MODEL_FULL", "gpt-5"),
}
JUDGE_MODEL_TIER = os.getenv("JUDGE_TIER", "full")
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")

# Reasoning effort per tier (GPT-5-family). If a model rejects it, llm.py retries without it.
REASONING_EFFORT = {
    "nano": os.getenv("EFFORT_NANO", "minimal"),
    "mini": os.getenv("EFFORT_MINI", "low"),
    "full": os.getenv("EFFORT_FULL", "medium"),
}

# USD per 1M tokens: (input, output). Check https://openai.com/api/pricing and edit if needed.
PRICING = {
    "gpt-5-nano": (0.05, 0.40),
    "gpt-5-mini": (0.25, 2.00),
    "gpt-5": (1.25, 10.00),
    "gpt-5.4-nano": (0.20, 1.25),
    "gpt-5.4-mini": (0.75, 4.50),
    "gpt-5.4": (2.50, 15.00),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "text-embedding-3-small": (0.02, 0.0),
}
for _tier in TIERS:  # e.g. PRICE_FULL="2.5,15" overrides the table for that tier's model
    _p = os.getenv(f"PRICE_{_tier.upper()}")
    if _p:
        _i, _o = (float(x) for x in _p.split(","))
        PRICING[MODELS[_tier]] = (_i, _o)

# ---- Environmental ESTIMATES (not measurements) --------------------------------------
# Anchor: Google (Aug 2025) measured a median Gemini text prompt at ~0.24 Wh, ~0.26 mL water,
# ~0.03 gCO2e. We scale energy by model tier per 1k "effective tokens"
# (output + reasoning tokens count fully, input tokens at 20%). Edit freely; the UI labels these as estimates.
WH_PER_1K_TOKENS = {
    "nano": float(os.getenv("WH_NANO", "0.04")),
    "mini": float(os.getenv("WH_MINI", "0.12")),
    "full": float(os.getenv("WH_FULL", "0.40")),
}
INPUT_TOKEN_WEIGHT = 0.2
WATER_L_PER_KWH = float(os.getenv("WATER_L_PER_KWH", "1.1"))   # data-centre WUE incl. cooling
CARBON_G_PER_KWH = float(os.getenv("CARBON_G_PER_KWH", "370"))  # ~US grid average, location-based

# ---- Cache ----------------------------------------------------------------------------
SEMANTIC_THRESHOLD = float(os.getenv("SEMANTIC_THRESHOLD", "0.90" if not MOCK else "0.72"))
CACHE_MAX_PROMPT_CHARS = 400
USE_LLM_CLASSIFIER = os.getenv("USE_LLM_CLASSIFIER", "false").lower() in ("1", "true", "yes")

DB_PATH = os.getenv("DB_PATH", os.path.join(os.path.dirname(__file__), "data", "promptprint.db"))

# Small cumulative allowances for the live demo, in estimated grams of CO₂.
ORG_BUDGETS_G_CO2 = {"engineering": 0.10, "marketing": 0.05, "support": 0.05}
BUDGET_WARN_AT = 0.8
BUDGET_MAX_TIER = "mini"
